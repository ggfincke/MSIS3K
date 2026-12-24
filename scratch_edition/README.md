# Compact Scratch campaign

## Build from source

The build reads private records and media under `scratch_edition/records/` and `scratch_edition/media/`, which this repository does not include. With access to the private library, `npm run assets:restore -- --zone compact` installs them. Set up the pinned toolkit, Node and uv as the [root README](../README.md#prerequisites) describes, then run the following from the project root with `SA3_TOOLKIT` set. Choose an unused output name. Both the archive and its JSON receipt are created locally.

```sh
uv run --locked --project "$SA3_TOOLKIT" python -B -m scratch_edition.verification output/compact.sb3
```

`npm run build:compact -- output/compact.sb3` checks the private inputs first, then runs the same command. Either way the job waits its turn in the local workload queue ([coordinator.py](../tools/verify/coordinator.py)).

The [verification entry point](verification.py) rejects missing, extra or changed media, packs through the toolkit, compares every packed entry to its source and records the selected toolkit, input digest, compiler environment, output hash and save measurements. The digest covers the sorted project-relative paths returned by `source_paths()`, each followed by a zero byte and the binary SHA-256 digest of its contents. A source change while packing invalidates the result.

## Change the campaign

- [program.py](program.py) assembles the 49 targets in serialized target-array order (`project.json` target order), which is distinct from Scratch VM scheduling order: the VM sorts executable targets by `layerOrder` at load time, and this archive has layer ties (three targets at layer 1 and two at layer 25). Its ordered act keys agree with the private record directory (`records/directory.json`). Keep act order explicit when defining a separate campaign.
- [actors](actors/) contains the Scratch scripts, visible names and target state: `stage.py`, `campaign_simulation/`, and grouped sprite subdirectories (`player/`, `ui/`, `audio/`, `world/`, `zones/`), listed in `project.json` target order in [actors/__init__.py](actors/__init__.py). [actor_data.py](actor_data.py) reads the costume and sound records, the larger lists and some texts from private JSON under `media/actor-data/`, one file per actor or module. [actor.py](actor.py) resolves declarations and [blocks.py](blocks.py) builds the connected blocks and shadows. Change a procedure by its role. Generated IDs can move when a script changes.
- [Stored records](RECORDS.md) describe the interpreter input, table names and format. [stored.py](stored.py) compiles the command dictionary and per-act data into two indexed PNGs using Python's runtime zlib level 9. The loader reads these in the project. Changes must agree with the loader, the directory, the sheet pins [content.py](content.py) reads from `media/sheet-pins.json` and the media catalog (`media/manifest.json`). Reproducing the pinned compressed PNG bytes requires a stock-zlib-compatible compressor (for example stock zlib 1.3.2; alternate libraries such as `zlib-ng` decode to identical raw sheet bytes but emit different compressed IDAT streams and fail the compressed-byte pins before publication). Verification distinguishes the uncompressed raw sheet stream from the compressed PNG bytes so record edits and compressor differences fail with distinct causes.
- [content.py](content.py) resolves the private media inventory (`media/manifest.json`). The campaign uses 402 shared source assets, 4,476 locally preserved blobs and the two generated sheets. All assets are checked by size, SHA-256 and Scratch MD5 filename. The build takes no prior project archive as input. Some campaign data and media are frozen sources from the six-zone edition. Edits to HFR gameplay do not regenerate compact commands automatically.

An IceCap editor note still cites the original `kinds/ice_hazards.py` path to keep the serialized project identical. The shared implementation is now in [IceCap hazards](../zones/icecap/objects/ice_hazards.py).

## Acceptance

Keep the six zones together. Use 5,000,000 bytes for both fresh and played project JSON, less than 10,000,000 bytes per asset and at most 200,000 entries per list. The toolkit's compact-media admission profile separately budgets decoded images. The compressed size of the whole archive is a different measurement.

The local build checks structural integrity, static diagnostics, lossless media and the stock VM's fresh serialization. Before delivery compare two independent builds, replay all 12 acts and 13 bosses, compare all input changes and final state, sample VM saves at transitions and tallies, and inspect movement, saving and reopening in an editor. A structural receipt alone cannot establish gameplay equivalence or the largest possible played save.
