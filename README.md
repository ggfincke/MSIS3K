# MSIS3&K

Modern Sonic in Sonic 3 & Knuckles (`ggfincke/MSIS3K`) is a public CI preview of the project's source tree for six Sonic 3 zones and twelve acts. The future & Knuckles campaign is not available.

## Scope and licensing

- This repository contains source code, tooling, web player code, synthetic tests, replay inputs with expected results, and lists of private file names. It contains no game art, audio, video recordings, donor projects, encoded records, or game downloads.
- The [MIT license](LICENSE) covers eligible original code only. See [NOTICE.md](NOTICE.md) for exclusions and third-party terms, and [CREDITS.md](CREDITS.md) for provenance and attribution.
- The Python generators for the TurboWarp and HFR campaigns are included, but they read private tables, art and audio, so a public checkout cannot build the game. The compact campaign's interpreter and the asset preparation tools are not included.
- Playable builds remain private and separate. No public asset mirror is available until release.
- This preview cannot build from a ROM. Scratch publication is a separate decision.
- Optional HFR remastered music support uses a player-supplied local remaster package; no soundtrack is included or distributed here.
- There is no outside contribution workflow for this preview. Hosted CI in [.github/workflows/public.yml](.github/workflows/public.yml) runs on the owner's own pushes and pull requests using synthetic fixtures without private assets.

## Prerequisites

Use these versions for the public checks.

- **Node `24.22.1`** from [.nvmrc](.nvmrc).
- **`uv` with Python `3.14`** from [.python-version](.python-version).
- **Agentic Scratch toolkit** cloned from [ggfincke/agentic-scratch](https://github.com/ggfincke/agentic-scratch) at the exact commit SHA pinned in [tools/core/toolkit-pin.json](tools/core/toolkit-pin.json) (`917c579bf00659eb3b6b6854263ced88c62d12d0`):

```sh
git clone https://github.com/ggfincke/agentic-scratch.git ../agentic-scratch
cd ../agentic-scratch
git checkout 917c579bf00659eb3b6b6854263ced88c62d12d0
npm ci
uv sync --locked --python 3.14
npm run build:authoritative
export SA3_TOOLKIT="$PWD"
cd -
```

Keep `SA3_TOOLKIT` set to the absolute checkout path. The public checks work without installing Chromium.

## Public checks

Run these from the repository root with `SA3_TOOLKIT` set. A fresh checkout reports missing inputs. The default status command summarizes them.

```sh
npm test
uv run --no-project python -B -m unittest discover -s tools/assets
uv run --no-project python -B -m unittest discover -s tools/verify
npm run typecheck
npm run assets:status
npm run verify:plan
npm run verify:plan -- --tier integrated --repairs
npm run verify:player -- --list
npm run verify:scratch -- --list
```

- `npm test` and `npm run test:public` run the public unit suite using synthetic fixtures.
- `npm run typecheck` checks a selected strict subset of modules in `tools/` and `web/`.
- `npm run assets:status` reports missing private inputs and toolkit availability; add `-- --verbose` for exact paths or `-- --json` for machine-readable output.
- `npm run verify:plan` inspects the verification profile and tape plan without running private builds.
- `--list` describes browser cases and their required inputs without starting a browser. The coordinator tests use simulated Linux resource controls.

## Reviewed changes

Public CI checks a proposed merge with the base branch's policy. For changes to the workflow, legal documents, anything under `tools/assets/`, the asset lock, dependency pins or the main check scripts, the owner reviews the complete diff, then adds `Reviewed policy COMMIT` to the PR description on a line by itself. Replace `COMMIT` with the full head SHA. Editing the description triggers a new check. Review the staged files and Git history locally before pushing to a public remote.

`MSIS3K required` passes only when both jobs succeed. Open `Source checks` for policy, documentation and Python failures. Open `Tooling checks` for toolkit setup, TypeScript, Node tests and missing-input diagnostics. A passing PR still needs separate local verification for any gameplay changes.

## Authorized local development

[assets.lock.json](assets.lock.json) pins the approved runtime release. Both restore commands below need the owner's private asset library, which is not shared. The public path indexes list expected filenames, including logical media paths. Their private file digests and provenance stay outside Git. The [compact program inventory](tools/assets/quarantined.txt) lists the interpreted commands, traversal data and lookup tables still under review. These files stay outside every asset bundle. The [extension inventory](tools/assets/dependencies.txt) lists the seven TurboWarp extension files that are supplied separately.

On a compatible checkout with a pinned release, select one source. The directory should contain `versions/` and `blobs/`. For Drive, configure rclone locally and point it at the assets folder. Keep the configuration outside the checkout.

```sh
npm run assets:restore -- --zone hydrocity --from DIRECTORY
npm run assets:restore -- --zone hydrocity --remote NAME:PATH
npm run assets:verify -- --zone hydrocity
```

Omit both source flags to restore from a verified local cache with `MSIS3_ASSETS` unset. The default selection and `--zone multi` cover the nine runtime groups. Each standalone zone needs shared, character and audio data plus its own zone bundle. Compact Scratch restoration is disabled. The nine groups exclude the entire compact edition. Use a fresh directory to switch versions. An existing file with different bytes blocks installation. Preserve your changes before retrying. Compilation never fetches inputs. Install the seven separately pinned TurboWarp dependency files from a verified local directory with `uv run --no-project python tools/assets/extensions.py install --from DIRECTORY`.

Only run private checks on reviewed, fully restored source. Never run outside PR code with private inputs. The full `npm run test:private` suite stays unavailable while compact records are quarantined. It also depends on local Hydrocity and IceCap certifications. The public default stays asset-free.

Local verification shares one Linux systemd allocation. A direct `npm run build:multi` defaults to fifteen minutes. A nested job keeps the earlier deadline. The ten-minute focused budget and the thirty-minute maximum for explicit batches include queue time. Use `npm run verify:status` to inspect the queue and `npm run verify:cancel -- PID` to cancel your job. A timeout leaves the batch incomplete. Resume it explicitly by repeating the same command with `--resume`. Completed steps are rechecked before reuse.

On an authorized checkout, use an immutable baseline directory containing `working-inputs.json`, `shas.txt` and the matching archives. Preview the scope with `npm run verify:plan -- --tier release`. For one zone use `npm run verify:focused -- --zones hydrocity --pre DIR --batch hydrocity`. Integrated repair comparisons use `npm run verify:integrated -- --repairs --pre DIR --batch repairs --minutes 30`. For acceptance use `npm run verify:release -- --pre DIR --batch acceptance --minutes 30`. Expand to soak with `--soak --resume` after reviewing acceptance. Real browser scenarios and played saves require separate local runs.

## Players

This source preview contains input sequences and expected replay results. Playable releases are separate. The HFR player can import a player-supplied remaster package and otherwise uses the original score. Genuine remaster compatibility still needs verification.

## Architecture

The Python generators author Scratch blocks. The merge tool combines separately generated zones into one campaign. The compact edition uses a separate record encoder and interpreter to fit Scratch save limits. The interpreter is not included here. The TypeScript HFR player loads a combined archive, schedules artwork and music, and supports the optional local soundtrack importer.

The [withheld source list](tools/assets/withheld.txt) identifies the compact and asset preparation modules that stay private. Builds start from private prepared inputs. Regenerating those inputs from the originals is a separate task that this repository does not cover. Some code comments point to `NOTES.md` and `README.md` files that are not part of this repository. The [authoring guide](engine/AUTHORING.md) describes the generated Scratch style.
