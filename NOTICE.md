# License scope and third-party notices

MSIS3&K (Modern Sonic in Sonic 3 & Knuckles, public source repository `https://github.com/ggfincke/MSIS3K`) is a non-commercial fan project. This public source preview covers the current six Sonic 3 zones (twelve acts) only; the & Knuckles campaign is not included.

## Original code under MIT

The MIT license in [LICENSE](LICENSE) applies only to original MSIS3&K source code and documentation in this repository that Garrett Fincke owns and can clearly license under MIT. Existing copyright notices and separate license terms continue to apply to all third-party works.

No reference, attribution, compatibility hook, or format note in this repository implies permission, endorsement, affiliation, or a license grant from SEGA, Sonic Team, or any other third-party rights holder or upstream author.

## Excluded intellectual property and private inputs

The MIT grant in [LICENSE](LICENSE) does not cover, and excludes the following material.

- SEGA, Sonic Team, Sega Technical Institute, Dimps, and other third-party intellectual property, characters, names, logos, and trademarks
- Game artwork, sprite sheets, custom redraws derived from game art, fonts, music, ROM renders, recordings, arrangements, sound effects, and voice clips
- The original game's program code, design and behavior, which this source recreates
- Donor Scratch and TurboWarp project archives, disassembled or decoded game tables and data, compiled compact campaign records, and playable `.sb3`, web, or standalone HTML builds

Restoring private inputs locally from an authorized private library does not bring those files under the MIT license.

## Recreated game behavior

The generators in `engine/`, `zones/` and `scratch_edition/` recreate the gameplay, physics, objects and bosses of Sonic the Hedgehog 3. Most were written by following the Sonic Retro `skdisasm` disassembly, and their comments and some names keep its routine labels so the behavior can be checked against the original. Most of the preparation tools in `tools/media/` and `zones/*/intake/` read the disassembly's files and follow its formats and routines in the same way. The base player physics and move code come from the Sonic Adventure 3 projects credited in [CREDITS.md](CREDITS.md), which also names the features that follow Sonic Mania and Sonic 3 A.I.R. The original game belongs to SEGA and its licensors. The MIT license covers only Garrett Fincke's own expression in these files. It grants no rights in the games and projects these files draw on, or in the disassembly.

## TurboWarp runtime and independent extensions

TurboWarp Scaffolding (`@turbowarp/scaffolding`, MPL-2.0) and the TurboWarp gallery extensions used by TurboWarp builds are independent third-party works that retain their own copyrights, notices, and licenses:

- **Gamepad** by GarboMuffin (`MIT AND MPL-2.0`), incorporating MIT-licensed work from `arpruss.github.io/gamepad.js`
- **Local Storage** by infernostars and GarboMuffin (`MIT AND MPL-2.0`)
- **Clipping & Blending** by Vadik1 (`MIT`)

The [extension installer](tools/assets/extensions.py) contains the one-line flipped-scissor correction (`y = height - y2`) and public dependency pins. Supply the upstream scripts separately. Keep the upstream and corrected copies with their notices for local tools and exported players. That patch does not relicense the upstream extension, and bare `.sb3` archives opened in ordinary TurboWarp load the unpatched gallery script. Downstream distributions that bundle TurboWarp Scaffolding or extension scripts must retain their copyright notices and license terms.

## Donor lineage and outside dependencies

MSIS3&K grew out of earlier Scratch and TurboWarp Sonic projects (listed in [CREDITS.md](CREDITS.md)). This public repository distributes no donor `.sb3` archives and does not relicense any third-party Scratch project or asset.

External tools, libraries, and format references used to build, test, or run MSIS3&K (including Agentic Scratch, TurboWarp, Node.js, Python, uv, esbuild, JSZip, pako, Playwright, Cloudflare Workers/Wrangler, Genesis Plus GX, FFmpeg, FLAC, LAME, Sonic Retro `skdisasm`, SonLVL, and FraGag's KensSharp under GNU LGPL-3.0) are independent works governed by their own licenses.

## Optional Sonic 3 A.I.R. remaster import

Sonic 3 A.I.R. and SpinnRG's remastered soundtrack are independent third-party works not affiliated with MSIS3&K. The optional soundtrack importer in `web/soundtrack.ts` reads only a local `audioremaster.bin` supplied by the player in the browser. MSIS3&K includes and distributes no soundtrack files, recordings, or Sonic 3 A.I.R. assets, and assumes no permission to redistribute them.

See [CREDITS.md](CREDITS.md) for source attributions.
