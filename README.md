# MSIS3&K

Modern Sonic in Sonic 3 & Knuckles (`ggfincke/MSIS3K`) is the source tree for six Sonic 3 zones and twelve acts. The future & Knuckles campaign is not available.

## Scope and licensing

- This repository contains source code, tooling, web player code, synthetic tests, replay inputs with expected results, and lists of private file names. It contains no game art, audio, video recordings, donor projects, encoded records, or game downloads.
- The [MIT license](LICENSE) covers eligible original code only. See [NOTICE.md](NOTICE.md) for exclusions and third-party terms, and [CREDITS.md](CREDITS.md) for provenance and attribution.
- The Python generators for the TurboWarp and HFR campaigns, the compact campaign and the asset preparation tools are included, but they read private tables, art and audio, so a public checkout cannot build the game.
- Playable builds remain private and separate. No public asset mirror is available until release.
- This repository cannot build from a ROM. Scratch publication is a separate decision.
- Optional HFR remastered music support uses a player-supplied local remaster package; no soundtrack is included or distributed here.
- There is no outside contribution workflow. Hosted CI in [.github/workflows/public.yml](.github/workflows/public.yml) runs on the owner's own pushes and pull requests using synthetic fixtures without private assets. [The gate](.github/workflows/gate.yml) restores the private assets on the owner's own branches to build and compare the game. It publishes no builds, files or caches.

## Prerequisites

Use these versions for the public checks.

- **Node** at the exact version in [.nvmrc](.nvmrc).
- **`uv` with Python `3.14`** from [.python-version](.python-version).
- **Agentic Scratch toolkit** cloned from [ggfincke/agentic-scratch](https://github.com/ggfincke/agentic-scratch) at the exact commit SHA pinned in [tools/core/toolkit-pin.json](tools/core/toolkit-pin.json) (`a5a491dd90867f39446be533831c40829bbdb918`):

```sh
git clone https://github.com/ggfincke/agentic-scratch.git ../agentic-scratch
cd ../agentic-scratch
git checkout a5a491dd90867f39446be533831c40829bbdb918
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

Public CI checks a proposed merge with the base branch's policy. For changes to the workflows, the hosted gate scripts, legal documents, anything under `tools/assets/`, the asset lock, dependency pins or the main check scripts, the owner reviews the complete diff, then adds `Reviewed policy COMMIT` to the PR description on a line by itself. Replace `COMMIT` with the full head SHA. Editing the description triggers a new check. Review the staged files and Git history locally before pushing to a public remote.

`MSIS3K required` passes only when both jobs succeed. Open `Source checks` for policy, documentation and Python failures. Open `Tooling checks` for toolkit setup, TypeScript, Node tests and missing-input diagnostics. The `MSIS3K gate` workflow then builds each zone the PR reaches, replays its recordings on both builds and compares them with the base. A merge into `main` needs both `MSIS3K required` and `Gate verdict`. [The hosted gate](tools/README.md#the-hosted-gate) says what it covers and what still needs a local run.

## Authorized local development

[assets.lock.json](assets.lock.json) pins the approved asset release. Both restore commands below need the owner's private asset library, which is not shared. The public path indexes list expected filenames, including logical media paths. Their private file digests and provenance stay outside Git. The compact campaign's data and the preparation tools' copied values have their own indexes and bundles. The [extension inventory](tools/assets/dependencies.txt) lists the seven TurboWarp extension files that are supplied separately.

On a compatible checkout with a pinned release, select one source. The directory should contain `versions/` and `blobs/`. For Drive, configure rclone locally and point it at the assets folder. Keep the configuration outside the checkout.

```sh
npm run assets:restore -- --zone hydrocity --from DIRECTORY
npm run assets:restore -- --zone hydrocity --remote NAME:PATH
npm run assets:verify -- --zone hydrocity
```

Omit both source flags to restore from a verified local cache with `MSIS3_ASSETS` unset. The default selection and `--zone multi` cover the nine runtime groups. Each standalone zone needs shared, character and audio data plus its own zone bundle. `--zone compact` adds the compact campaign to those nine, and `--zone regeneration` restores only the values the preparation tools read. After pulling a newer asset lock, run the same restore again. It replaces files that still match an earlier release and removes ones the new release dropped. A file you edited yourself blocks the restore and stays untouched. Preserve your changes before retrying. Compilation never fetches inputs. Builds need `flac` 1.5.0 on your PATH. Replays and browser checks need Chromium, which you install by running `npx playwright install chromium` in the toolkit folder. Install the seven separately pinned TurboWarp dependency files from a verified local directory with `uv run --no-project python tools/assets/extensions.py install --from DIRECTORY`.

Only run private checks on reviewed, fully restored source. Never run outside PR code with private inputs. The full `npm run test:private` suite also needs the compact records. It also depends on local Hydrocity and IceCap certifications. The public default stays asset-free.

Local verification shares one Linux systemd allocation. A direct `npm run build:multi` defaults to fifteen minutes. A nested job keeps the earlier deadline. The ten-minute focused budget and the thirty-minute maximum for explicit batches count from the moment a job starts. Waiting has its own limit of two hours. Use `npm run verify:status` to inspect the queue and `npm run verify:cancel -- PID` to cancel your job. Exit 75 means the queue stopped the job, usually because memory ran low, so run it again. Exit 124 means it ran out of time. For a single build or replay, set `MSIS3_BUDGET_SECONDS` to allow more, up to 1800. A timeout leaves the batch incomplete. Resume it explicitly by repeating the same command with `--resume`. Completed steps are rechecked before reuse. On macOS, builds and certification run one at a time with a time limit, but no CPU or memory limit. Replays, browser checks, `verify:status` and `verify:cancel` need Linux.

On an authorized checkout, use an immutable baseline directory containing `working-inputs.json`, `shas.txt` and the matching archives. Preview the scope with `npm run verify:plan -- --tier release`. For one zone use `npm run verify:focused -- --zones hydrocity --pre DIR --batch hydrocity`. Integrated repair comparisons use `npm run verify:integrated -- --repairs --pre DIR --batch repairs --minutes 30`. For acceptance use `npm run verify:release -- --pre DIR --batch acceptance --minutes 30`. Expand to soak with `--soak --resume` after reviewing acceptance. Real browser scenarios and played saves require separate local runs.

### Local asset edits

Every build first compares the restored inputs with the pinned release and refuses if one differs. To build with your own changes, set `MSIS3_LOCAL_EDITS=1`. After changing a picture or sound, run `npm run assets:refresh` first, because the build also checks each one against the hash in its catalog:

```sh
npm run assets:refresh
MSIS3_LOCAL_EDITS=1 npm run build -- --zone icecap
```

The refresh finds the edited files itself and updates every catalog that lists them: a zone's `media-catalog.json` (or `.json.gz`) and `polish-assets.json`, or the shared catalogs in `assets/`. Run it again after each further edit. To undo an edit, put the original file back and run it once more. A sound edit also rewrites `assets/flac-pins.json`, which needs all six zones restored and may wait in the job queue.

If a listed file is missing, damaged or in another format, the refresh names it and changes nothing. Save pictures as 8-bit RGBA or indexed PNG and sounds as 16-bit WAV. If a picture's size changed, it says which fields of the catalog entry to set first. HUD art, menu pictures and pose sheets have no size in their entry and nothing checks it, so keep theirs. Many Angel Island terrain pictures are copies the game never draws. The refresh refuses those and names the one to edit. A new file needs its own entry, so copy a similar one and change its name and path. The donor frames in `reference/sa3/prepared/` can't be edited this way.

The check then lists how many files you edited or removed and accepts them. Links, inputs that were never restored and files that fail a basic format check still stop the build. Any other changed file counts as your edit, a damaged one included, so check the names with `npm run assets:status -- --verbose`. The build record lists what differs from the release in `unreleasedInputs`. An edited frame or sound shows up there as the catalog that names it. Freezing a baseline, `verify:release` and Hydrocity's Scratch release ignore the setting and accept pinned assets only. A file only counts as edited if it matched the pinned release here before. After pulling a newer lock, set your edits aside, restore, then put them back. [Asset releases](tools/README.md#asset-releases) explains how to turn your edits into the next release.

## Players

This repository contains input sequences and expected replay results. Playable releases are separate. The HFR player can import a player-supplied remaster package and otherwise uses the original score. Genuine remaster compatibility still needs verification.

## Architecture

The Python generators author Scratch blocks. The merge tool combines separately generated zones into one campaign. The compact edition uses a separate record encoder and interpreter to fit Scratch save limits. Its compiled command records are private data. The TypeScript HFR player loads a combined archive, schedules artwork and music, and supports the optional local soundtrack importer.

Builds start from private prepared inputs. The preparation tools in `tools/media/` and `zones/*/intake/` make those inputs from the original game files and sprite sheets, which are not included. The [engine](engine/README.md), [tools](tools/README.md), [compact](scratch_edition/README.md) and zone guides sit beside the code they explain. The [authoring guide](engine/AUTHORING.md) describes the generated Scratch style.
