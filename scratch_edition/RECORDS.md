# Stored level data records

[stored.py](stored.py) rebuilds the two `level data` costumes of `Level data sheets` from the files under `scratch_edition/records/`. The runtime reads them back through `Level byte probe` and the `Campaign Simulation` record loader, so every byte the loader fetches comes from those files. They hold original game data and stay private. This guide describes their format only, and its source paths are relative to that folder. Editing a source changes both the uncompressed raw sheet byte stream and the compressed PNG hashes; take costume entries from `stored.costumes()` and the directory lists from `stored.directory()` instead of copying old hashes, and update the stored-sheet pins in `scratch_edition/media/sheet-pins.json`, which [content.py](content.py) checks, and the matching `"source": "stored"` entries (`md5ext`, `size`, `sha256`) in `scratch_edition/media/manifest.json`.

## Layout

`directory.json` lists the acts (`acts`) in `pack acts` order and the records (`records`) in id order, each with its `id`, `kind`, `source` and optional `start`. A record starts where the previous one ended unless it pins a `start`. The pins keep the original layout, where `load Angel Island art` addresses its records by literal cursor and the table archive starts the second sheet. A record with no bytes gets start `-id` and size 0, as the loader expects. One record holds at most 199,999 bytes, the most one Scratch list can carry. The byte stream fills 2 sheets of 1,040,400 bytes. Each sheet is 5x3 tiles of 408x340 texels, two texels per byte, stored as a 2048x1024 4-bit PNG with the fixed 16-colour palette, unfiltered rows and zlib level 9.

## Record kinds

| Ids | Kind | Source | Loaded by |
| --- | --- | --- | --- |
| 1-12 | geometry | `geometry/<zone>-<act>.json` | `load selected level` via Stage `pack act starts` / `pack act sizes`, then `unpack active fields` |
| 13-14 | art | `art/angel-island-<act>.json` | `load Angel Island art` |
| 15-26 | retired foreground | `terrain/foreground-<zone>-<act>.json` | nothing; kept so the sheets match |
| 27-38 | hydrocity terrain | `terrain/hydrocity-act-<n>.json` (acts 3 and 4 only) | `install active terrain` (record act + 26), `install Hydrocity records` |
| 39-50 | act commands | `commands/act-<zone>-<act>.txt` | `install active terrain` (record act + 38), `install active act commands` |
| 51 | shared tables | `tables/shared.json` | `open shared game archive`, `decode shared numeric tables` |
| 52 | table archive | `tables/traversal.json` plus the geometry directory | `install stored table archive` |
| 53 | command archive | `commands/` | `install stored command archive`, `unpack stored command tables` |

## Sources

- **Geometry.** One file per act in `pack acts` order. `fields` maps each level field to its values in Scratch form: numbers, exact binary fractions or text. The pack directory in record 52 is derived from these files: field names sorted, streams numbered by first use across acts, text values numbered by first use, scale taken from the finest fraction. An act record holds each stream it uses once, at the offset of its first field. `patched literal runs` lists `[index, length]` runs whose bytes were rewritten in place after encoding. The encoder treats each run as a new literal and then writes the current value over that literal.
- **Art.** Lists in slot order for Angel Island Act 1 and Act 2, as `Island <act> art <name>` lists of the original loader. The record is the checked `FL` version 1 stream.
- **Retired foreground.** The `Development terrain` fields per act with their `differential` flag. Rows are the distinct non-constant streams in field order.
- **Hydrocity terrain.** The `cells`, `slots`, `run rows` and `runs` streams at widths 2, 2, 2 and 3.
- **Commands.** `dictionary.txt` holds one `op operand` entry per line; the line number is the dictionary index used by `native command program` and `native command operands`. The operand is JSON, so `1` and `1.0` stay distinct. `program.txt` holds one command per line, with the line number as the command address. Each command must match a dictionary entry. `lookups.json` holds `stored lookup data` and the `[offset, length]` pairs behind `stored lookup offsets` and `stored lookup lengths`. In `act-*.txt`, `@address` starts a run of commands that replaces the program from that address while the act is loaded.
- **Tables.** `shared.json` holds the shared numeric lists in decode slot order. `traversal.json` holds the `row ids`, `row families` and `expected kinds` lists that become `traversal row ids`, `traversal row families` and `traversal row expected kinds`.

## Compression and diagnostics

`stored.py` encodes each sheet with Python's runtime `zlib.compress(..., 9)`, and `media/sheet-pins.json` plus `media/manifest.json` in `scratch_edition/` pin the results: the MD5 filename of each PNG with the SHA-256 of its uncompressed record bytes in the first, its byte size and SHA-256 in the second. Reproducing both pinned streams byte for byte requires a stock-zlib-compatible compressor (such as stock zlib 1.3.2). Alternate implementations such as `zlib-ng` produce valid PNGs that decode back to identical raw sheet bytes, but emit different compressed IDAT streams (changing both MD5 filenames and sizes) and fail the compressed-byte pins before publication; do not weaken the byte pins.

Verification separates raw uncompressed sheet stream checks from compressed PNG byte checks so the two failure modes stay distinguishable before output is published: a raw-stream mismatch points to changed or inconsistent record data, whereas a matching raw stream with a compressed PNG mismatch points to a zlib/compressor difference.

## Decoder constants

The encoders assume what the shipped decoders hard-code: `pack alphabet` (67 symbols), the 65-symbol level alphabet shared by `hcz terrain alphabet`, command index tiers of 34 single symbols and 28 two-symbol prefixes, and record 52 starting with six `0` rows. `stored.py` names these next to the record hooks.
