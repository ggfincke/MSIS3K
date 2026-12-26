# Original files

Where the game's original art, level data and sound come from, which preparation tool reads each file, and which folder holds the result.

None of these files are in this repository. Builds start from finished files that the private asset library restores, so you only need the originals to make those files again. [Asset preparation](../README.md#asset-preparation) lists what each tool writes, and [CREDITS.md](../../CREDITS.md) says where the game uses each source.

## Sources and credits

The games, art and sound belong to SEGA, Sonic Team and the other studios named in [CREDITS.md](../../CREDITS.md). The people below ripped or preserved them.

| Original | From | Credit | Kept in |
| --- | --- | --- | --- |
| Sonic 3 & Knuckles disassembly | [Sonic Retro `skdisasm`](https://github.com/sonicretro/skdisasm/tree/044fa46725c71187399e13f5ddb70e11d32dc024) | Preserved by Sonic Retro disassembly contributors | `reference/s3k/skdisasm/` |
| Sonic 3 sound effects | [The Sounds Resource](https://sounds.spriters-resource.com/sega_genesis/sonicth3/asset/396157/page-1/) | Mr Lange | `reference/s3k/sonic3-sfx/` |
| Sonic Advance 3 Sonic sheet | [The Spriters Resource](https://www.spriters-resource.com/game_boy_advance/sonicadv3/asset/7143/) | Ren "Foxx" Ramos | `reference/player/polish/advance3.png` |
| Sonic Advance 3 Knuckles sheet | [Sonic Galaxy mirror](https://www.sonicgalaxy.net/sprites-gba-sa-3/) ([image](https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/knuckles.png)) | Ren "Foxx" Ramos | `reference/hydrocity/polish/advance3-knuckles.png` |
| Sonic Advance 3 Tails sheet | [Sonic Galaxy mirror](https://www.sonicgalaxy.net/sprites-gba-sa-3/) ([image](https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/tails.png)) | Ren "Foxx" Ramos | `reference/marble-garden/polish/tails-advance-3.png` |
| Sonic Advance 3 Super Sonic and Dr. Eggman sheet | [Sonic Galaxy mirror](https://www.sonicgalaxy.net/sprites-gba-sa-3/) ([image](https://www.sonicgalaxy.net/wp-content/img/sprites/gba/sa3/supersonic-robotnik-2.png)) | Bonzai ("Ripped by Bonzai, Credit would be nice") | `reference/player/polish/sa3-supersonic-robotnik-2.png` |
| Sonic Advance special stage sheet | [The Spriters Resource](https://www.spriters-resource.com/game_boy_advance/sonicadv/asset/6583/) | AsuharaMoon | `reference/player/polish/advance1.png` |
| Sonic Rush boost effects | [The Spriters Resource](https://www.spriters-resource.com/ds_dsi/sonicrush/asset/145937/) | Uploaded by Chor64 | `reference/player/polish/rush-boost.png` |
| Sonic Unleashed player sounds | [The Sounds Resource](https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/427199/) | Random Talking Bush | `reference/player/sonic-unleashed-sfx/` |
| Sonic Unleashed voices | [The Sounds Resource](https://sounds.spriters-resource.com/xbox_360/sonicunleashed/asset/395240/) | Voiced by Jason Griffith. Ripped by Random Talking Bush with Chaofanatic | `reference/player/sonic-unleashed-voices/` |
| Older Sonic 3 music rip | [Zophar's Domain](https://www.zophar.net/music/sega-mega-drive-genesis/sonic-the-hedgehog-3) | Dark Pulse and Hendricks266 | `reference/s3k/music/` and `reference/s3k/sonic3-vgm/` |

The older music rip is kept for reference only. No tool makes sound from it any more, and the composer names in its files are unverified.

A few inputs were made for this project. The spinning-column twirl (`column-twirl-v16.png` and its `.piskel` file) and the ramp and vine pose sheets in `assets/player/pose-sheets/` are hand redraws based on the Advance 3 Sonic sheet.

## Set up the disassembly

```sh
git clone https://github.com/sonicretro/skdisasm reference/s3k/skdisasm
git -C reference/s3k/skdisasm checkout 044fa46725c71187399e13f5ddb70e11d32dc024
```

It holds both the Sonic 3 and the Sonic & Knuckles data. `sonic3k.asm` is the reference for how the port should behave. A few tables still come from `s3.asm`.

`prepare-assets.py` stops if the checkout is at another commit. A full run also stops if the checkout has local changes. The shared preparation code compares every disassembly file it reads with the pinned commit, so an edited file never gets through unnoticed.

`decode-level.py` is less strict and takes any copy through `--source`. It records links to the public repository only when the copy is at the pinned commit, no file is missing and every file matches. Otherwise it marks the source as modified or unversioned.

## Decode a level

```sh
uv run tools/media/decode-level.py --zone hydrocity --act 1
uv run tools/media/decode-level.py --zone hydrocity --act 1 --check
```

All six zones work, with `--act 1` or `--act 2`. `--check` compares the result with the files on disk and writes nothing. It exits with an error if a file differs or is missing. The asset library doesn't include `source-inventory-act<N>.json`, so after a restore that one shows as missing even when every decoded file matches. A normal run leaves unchanged files alone.

The decoder finds every file through the game's own tables in `sonic3k.asm` and `Lockon S3/LockOn Data.asm`, where the Sonic 3 zones' data labels live. Each act is row `zone * 2 + act - 1`. It reads:

- Art and palettes from `LevelLoadBlock` and `PalPoint`.
- The layout from `LevelPtrs`, collision from `SolidIndexes` and camera limits from `LevelSizes`.
- Objects and rings from `SpriteLocPtrs` and `RingLocPtrs`, with object ids named through `Sprite_Listing3`.
- The start from `Sonic_Start_Locations` and the water level from `StartingWaterHeights`.
- Tile animation from `Offs_AniFunc` and `Offs_AniPLC`, and the palette cycle routine from `OffsAnPal`.

The results go to `reference/<zone>/decoded/act<N>/`:

| File | Holds |
| --- | --- |
| `level.json` | The table entries used for the act: size, start, camera limits, water, palettes, art, collision, tile animations and palette cycle |
| `layout.json` | The foreground and background chunk grids |
| `objects.json`, `rings.json` | Placements, each object with its id, label, subtype and flips |
| `tiles/`, `blocks/`, `chunks/` | Decompressed art. `combined.bin` joins the primary and secondary parts in load order |
| `art/<set>/` | Art the game loads partway through an act: Angel Island's intro, flames and bombership, IceCap's act transition and Launch Base's Death Egg |
| `Levels/` and other source folders | Byte copies of the collision, palette and start files, under their disassembly paths |

It also writes `reference/<zone>/source-inventory-act<N>.json`, a list of every source file and its hash.

A few things to know when reading the results:

- The act 1 run also writes what both acts share: the height, rotated height and angle arrays, Sonic's palette, some enemy art and tables such as `SineTable`. Readers take these from `act1/`.
- The object and ring placements are the Sonic 3 & Knuckles ones, not the Sonic 3 alone files ending in `-S3.bin`.
- Collision in these zones is two banks of 768 big-endian words, one after the other, not interleaved pairs. Their height and angle arrays come from `s3.asm`, which matches `sonic3k.asm` on every shape these zones use.
- Tile animation durations are raw. The game shows each frame for that value plus one ticks.
- The decoded act isn't always the act on screen. Angel Island loads the act 2 map at the forest fire but still counts as act 1 until the Fire Breath fight ends.

The decoder only covers what the level tables name. Zone preparation reads art and palettes that event code loads, such as the chunks `MGZ2_ModifyChunk` swaps in, `Pal_MGZFadeCNZ` and Carnival Night's `ArtUnc_AniCNZ__6`. Object, boss and event behavior is ported by hand from `sonic3k.asm`. Knuckles' start locations are not decoded.

The Kosinski decoders are in [s3k_codec.py](s3k_codec.py). The Nemesis and sprite mapping decoders are in [s3k_assets.py](s3k_assets.py). Sonic Retro's SonLVL and FraGag's KensSharp were references for those formats ([credits](../../CREDITS.md#format-references-runtime-and-turbowarp-extensions)).

## What each tool reads

Every tool here needs the `regeneration` bundle, which holds the crop boxes, frame lists and other copied values. Tools that read sprite sheets, music or Unleashed sounds also need FFmpeg installed, except the Node one.

| Tool | Originals it needs |
| --- | --- |
| [decode-level.py](decode-level.py) | The disassembly |
| [prepare-assets.py](prepare-assets.py) | The disassembly, the zone's two decoded acts, the Sonic 3 sound effects and the music renders with their `music-rom.json` |
| [prepare-player-assets.py](prepare-player-assets.py) | The disassembly, the Advance 3 Sonic and Rush sheets with their saved web pages, `idle-curation-reference.json`, both Unleashed folders, their original zips and the voice transcripts |
| [prepare-engine-assets.py](prepare-engine-assets.py) | The disassembly, the Sonic 3 sound effects and the music renders |
| [prepare-tails-assets.py](prepare-tails-assets.py) | The disassembly, the Advance 3 Tails sheet and the Sonic 3 sound effects |
| [prepare-knuckles-assets.py](prepare-knuckles-assets.py) | The disassembly and the Advance 3 Knuckles sheet |
| [prepare-carried-assets.py](prepare-carried-assets.py) | The Advance 3 Sonic sheet, plus two zones' finished copies of the same pose to compare |
| [prepare-oneup-assets.py](prepare-oneup-assets.py) | The disassembly and every zone's finished media catalog, so run it after the zones |
| [prepare-advance-spindash.mjs](prepare-advance-spindash.mjs) | The Advance 3 Sonic sheet. It runs on Node with `SA3_TOOLKIT` set |

Three zones need more for `prepare-assets.py`:

- Angel Island reads the Advance 3 Sonic, Super Sonic, Tails and Knuckles sheets, and a full run needs the source inventories. The bundles leave those out, so decode both acts first.
- IceCap reads the Advance 3 Sonic sheet and the Sonic Advance special stage sheet for the snowboard.
- Launch Base reads the Advance 3 Sonic sheet, the column twirl, the ramp pose sheet and the finished `assets/characters-catalog.json`. Run the Tails and Knuckles tools first.

Each `zones/<zone>/intake/prepare-polish-assets.py` cuts the zone's extra poses:

| Zone | Originals it needs |
| --- | --- |
| Angel Island | The disassembly, the Advance 3 Sonic, Knuckles and Super Sonic sheets, the saved Super Sonic page, and the ramp and vine pose sheets |
| Hydrocity | The disassembly, the Advance 3 Sonic and Knuckles sheets, the Rush sheet and the column twirl. Run `prepare-player-assets.py` first |
| Marble Garden | The Advance 3 Sonic and Tails sheets and the column twirl |
| Carnival Night | The Advance 3 Sonic and Tails sheets and the column twirl |
| Launch Base | The disassembly and the four files its `prepare-assets.py` reads. It only redoes the poses for riding the zone's objects |

IceCap has no polish script. `prepare-assets.py` writes its snowboard poses. Hydrocity's script also opens `rush-user-sheet.png`, a second Rush image it only compares with the downloaded sheet. No art comes from it.

The crop boxes for Tails, Knuckles, Hydrocity and Marble Garden came from a private sprite catalog, and those four scripts check them against it. Without the catalog they stop. Pass `--without-curation` to go on without that check.

`prepare-assets.py --refresh-records` checks the finished files against their sources and rewrites the records without making media again. It still needs the pinned disassembly commit. With or without that flag, the tool copies `music-downloads.json`, the file list of the older music rip, into the zone's record.

## How the music was made

The music is rendered from the Sonic 3 & Knuckles lock-on ROM. The renderer is [Genesis Plus GX](https://github.com/libretro/Genesis-Plus-GX) (the libretro core) with Nuked YM2612 sound and no audio filter. It steps frame by frame instead of playing in real time, and keeps the core's own 44,100 Hz stereo 16-bit output at the NTSC rate of 59.92 Hz.

Each song is queued from the level select's sound test after the sound driver stops. That gives the Sonic & Knuckles versions of the miniboss, Knuckles, 1-up and invincibility themes, as in the combined game.

The cuts follow the sound driver:

- One pass of a song is its period in driver ticks, found from the tracks' data pointers, stack pointers and note timers.
- The intro is whatever plays before that sequence starts to repeat. A song that repeats from its first tick has no intro, like both Angel Island tracks.
- A loop is one whole later pass, never the first. Its start then carries the end of the previous pass, exactly as the game loops. When several passes would do, the cut keeps the one whose start best matches the start of the next pass.
- A jingle runs from its first sound until its tracks stop, plus the release.

Loop counts from VGM files were not used. Those were logged at exactly 60 Hz, about 0.13% faster than the hardware, and some passes come out one frame short.

The result is one lossless FLAC per piece, plus `music-rom.json` with the ROM, emulator settings, cut points and sample hashes. The tools only decode the FLACs and check the samples against those hashes. The program that renders and cuts the songs is not in this repository.

IceCap and Launch Base keep their act music in their own `reference/<zone>/music-rom/`. Everything else is in `reference/s3k/music-rom/`.

## How the sounds were made

- **Sonic 3 effects:** byte copies of the ripped WAVs, picked by their id in the `sfx_*` list of `sonic3k.constants.asm`. A WAV that differs from the pinned asset release stops the run. If the original zip is missing, the record says so and lists the extracted files instead. It only calls them verified when the checkout has that release's file list.
- **Unleashed move sounds:** trimmed and turned down 4 dB so they sit with the Sonic 3 effects. The boost sounds keep their level. The boost loop is only the looping part of the rip.
- **Unleashed voices:** turned up 5 dB with a limiter. The rip only numbers its clips, so a local Whisper `base.en` transcript identifies each line.

The Unleashed WAVs only come out byte for byte the same on the machine that first cut them, because FFmpeg's filters use floating point. To change art on another machine, run `prepare-player-assets.py --art-only`, which checks the existing sounds and keeps them.

## What a restore brings back

[Authorized local development](../../README.md#authorized-local-development) covers the restore commands. The bundles hold finished files and only some of the originals:

| Bundle | Folders from this page |
| --- | --- |
| `audio` | The Sonic 3 effect WAVs, the shared music FLACs, the Unleashed WAVs and `assets/engine/sounds/` |
| `shared` | `assets/engine/art/` and `reference/s3k/tables/`, a copy of the game's `arctan.bin` that the engine reads |
| `characters` | `assets/player/` with the two pose sheets, and `assets/sonic-advance-spindash/` |
| Each zone | `reference/<zone>/decoded/` and `zones/<zone>/assets/`, plus the act music FLACs for IceCap and Launch Base |
| `regeneration` | `reference/regeneration/`, one file per preparation tool |

No bundle holds the disassembly, the sprite sheets and their saved pages, `idle-curation-reference.json`, `music-rom.json`, the original zips, the sound rip's readme, the voice transcripts, the older music rip and its list, or the source inventories. You need your own copies of those to run most tools here.

## TurboWarp extensions

`reference/turbowarp-extensions/` holds three gallery extensions: Gamepad, Local Storage and Clipping & Blending. Their authors, links, licenses and the one local correction are in [CREDITS.md](../../CREDITS.md#format-references-runtime-and-turbowarp-extensions). [extensions.py](../assets/extensions.py) checks and installs them from a local folder.
