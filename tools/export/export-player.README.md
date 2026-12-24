# Offline player export

Run from the repository root with Node 24 and the configured toolkit checkout (`SA3_TOOLKIT`, or the default toolkit location):

```sh
node tools/export/export-player.ts --artifact /path/to/archive.sb3 --out /path/to/NEW.html
```

The exporter refuses an existing HTML or receipt. It writes `NEW.html` and `NEW.html.receipt.json`. Export 60 fps and HFR archives separately if you want standalone players for both. Exporting does not build, promote, edit an archive, or change pointers.

Open the HTML directly in a modern desktop browser, including on a Mac. No server, network connection, Node installation, or adjacent files are needed to play. Click **Start game** to start audio and gameplay. Native keyboard input, gamepad, options, Stop, Restart game and Fullscreen use the same player as `tools/play/play.mjs`. Local storage remains the browser's own storage; persistence and sharing between `file://` paths depend on browser policy. Moving or renaming a file may change its saved options. Fullscreen and gamepads require browser/device support.

The archive, installed TurboWarp scaffolding runtime and all three pinned local extension scripts are embedded. The existing security manager allows only those gallery identities and rewrites them to embedded blobs. The export's content security policy blocks network connections. There is no network fallback. Initialization errors appear beside the controls. The receipt names the archive SHA-256, profile/settings, source file hashes and Git state, toolkit commit/dist identity and installed versions, runtime SHA-256, vendor SHA-256 values and generated HTML SHA-256. The receipt is a provenance record, not a gameplay certificate. `msis3-attribution` in the HTML retains asset credits, runtime license, extension authors/licenses and source locations; runtime legal comments and extension headers remain embedded.

**Bare SB3 limitation:** opening an SB3 in ordinary TurboWarp fetches the unpatched gallery Clipping & Blending extension. The SB3 does not carry MSIS3's corrected script. Use the bundled offline HTML for the approved fractional scissor correction. The [extension installer](../assets/extensions.py) holds the exact one-line patch and the pins, and keeps the complete upstream script beside the corrected one in `reference/turbowarp-extensions`. Scratch builds remain extension-free fallbacks.
