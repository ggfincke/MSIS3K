# MSIS3 HFR Edition

Use the web player to get the new menus, input mapping and optional media. Opening the SB3 directly uses the built-in menus. Both use the same 14-zone campaign.

## Playing

For local play, run `node play.ts` with Node 24 or newer in the exported directory, then open [the player](http://127.0.0.1:4173/). Keep the terminal open until you finish. Press Ctrl+C to stop it. If the port is busy, use `PORT=4174 node play.ts` and open the address it prints. Each port has its own saved settings.

The menus work while the game loads. If you pick an act before it is ready, a loading screen shows until it is. Back cancels the pick.

Choose **Start** for Angel Island or **Act Select** for one of 24 stages, then pick an available character. Sky Sanctuary uses the route for your character. Knuckles finishes there. **Enter Code** asks for a character before opening the game's code screen. Doomsday requires Sonic or Sonic & Tails with all seven emeralds and a Death Egg clear or valid Death Egg code. Restart spends a life. Restart and Quit both open on Cancel.

| Action | Keyboard | Standard gamepad |
| --- | --- | --- |
| Move or change a setting | Arrow keys | D-pad or left stick |
| Select / Back | Enter / Escape | A / B |
| Change options tab | Tab / Shift+Tab | RB / LB |
| Jump or home / Boost | Z / X | A / X |
| Pause | Enter or Escape | Start |

Click or press a key once to allow browser audio. Fullscreen may require a click or key press. Press M to mute or restore music. At pause, R and Q open Restart and Quit confirmations.

**Options** is available from the title and pause screens. Each tab has **Advanced** and its own **Restore defaults**. Reassigning a control already in use swaps the two bindings. The browser stores preferences for this site under `msis3-player:hfr-v1`. Private browsing or blocked storage can limit persistence. Imported files stay in memory for this page only. After a reload, a star marks a choice that needs its files again.

## Display and performance

Start with **Display** for the frame limit, **Auto** resolution, **Fit** and **Smooth motion** on. The simulation runs at 60 ticks per second with up to four catch-up ticks per frame. The browser schedules drawing at display refresh. The optional 60 to 240 FPS limits can reduce work on faster displays. They cannot force a browser or GPU to deliver a particular refresh rate. Turning off Smooth motion draws the discrete simulation poses.

Auto follows screen density. 720p, 1080p, 1440p and 4K change the render buffer. The logical view remains 640 × 360 at 16:9. Integer fit leaves borders when necessary. On a slow GPU, try 720p before reducing World detail. Frame statistics show measured FPS and the 95th percentile of frame intervals and step times. These timings describe browser frames. Actual panel refresh can differ.

## Optional media

- **Audio → Advanced → Import remaster** reads a local Sonic 3 A.I.R. `audioremaster.bin` (OPCK v3). Use your own copy of the remaster by SpinnRG. It is not included here. Each act can inherit the main setting or select its own recording, including prototype variants when available. Missing or undecodable tracks fall back to the supplied score. Boss themes, jingles and event music stay native. Browser support for Vorbis is required for the import.
- **Audio → Advanced → Import voice clips** accepts local audio your browser can decode, up to 4 MiB and 15 seconds per clip. Select files together to replace the current set. Missing cues use the bundled Unleashed lines. For example, use `jump-1.ogg` and `jump-2.ogg` for both jump takes. The optional `unleashed-voice-` prefix also works. Supported stems are listed below.
- **Graphics → Advanced → Import Sonic poses** accepts PNGs named after Sonic costumes. For example, `run1.png` through `run8.png` replace the classic right-facing run. Dry poses also supply their wet counterparts unless overridden, such as `icz-wet-run1.png`. Missing poses keep their original art. Use files up to 256 × 256 pixels and 2 MiB each, at most 1,024 files and 16 MiB per import. The Classic style uses the existing alternate run. Palette and run selections do not change abilities.

```text
here-we  go  lets-go  jump-1  jump-2  boost-1  boost-2
hurt-1  hurt-2  hurt-3  death  cheer-1  cheer-2  cheer-3
feeling-good  boss  result-beautiful  result-sweet  result-not-bad  result-no-problem
```

## Build and stage

Building needs the source repository with its toolkit configured, its private inputs restored, Node 24 and uv. Run from the project root. Use the archive path printed by the build and choose a fresh output directory.

```sh
npm run build -- --zone multi --archive turbowarp-hfr
npm run export:hfr -- --artifact "$archive" --out "$new_directory"
```

The exporter checks the display profile, web controls, extension URLs, map music and referenced files. It uses local web previews where available and the corresponding zone menu shots for the remaining stages. It creates a small web shell under `public/` and a separate SHA-256-named campaign in `archives/`. The browser verifies that digest before loading the project. Use HTTPS or localhost with the archive route served from the same origin. See the staged README for hosting. Opening index.html as a local file cannot serve this package.
