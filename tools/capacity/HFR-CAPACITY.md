# Capacity and high-refresh measurements

`tools/capacity/capacity.ts` measures how big a multi-zone build is and how well it runs on fast displays. It reports workspace and archive budgets, media, lists, memory, load times and frame times. It can also build a larger synthetic campaign, 14 zones by default, to see what more zones would cost.

It works on a separate copy, so your normal builds stay untouched.

## Before you start

- `--help` works on any checkout. Every other command needs the restored private files. Without them it lists what is missing and stops.
- Commands run on Linux inside the shared verification allocation. A command gets ten minutes once it starts, after waiting up to two hours for its turn. Set `MSIS3_BUDGET_SECONDS` for more, up to 1800. `hfr` and `measure` also reserve the GPU unless you pass `--swiftshader`. See [Authorized local development](../../README.md#authorized-local-development).
- Use the pinned Node version and set `SA3_TOOLKIT` ([prerequisites](../../README.md#prerequisites)).
- Run timings on an otherwise idle machine.

The examples below write to `/tmp`. Any folder works for a build if it is empty or new and sits outside the repository's `zones/` folder. Output paths inside `zones/` or at the repository root are refused before any work starts.

## Build a separate campaign

```sh
node tools/capacity/capacity.ts build \
  --stage /tmp/msis3-capacity-14z \
  --zone-count 14 \
  --replicate 3 \
  --archive turbowarp-hfr
```

The tool copies the public source files, restored runtime files, TurboWarp extensions and pinned release manifest into the stage folder. They are real copies, with no links back to your checkout. It then runs the normal multi-zone build there. It hashes the live build pointers in `zones/*/evidence/` before and after, and fails if one changed.

| Flag | Meaning |
| --- | --- |
| `--stage DIR` | Where to build. Required |
| `--zone-count N` | Total zones, 14 by default. At least the real zones, at most the real zones times `--replicate` |
| `--replicate N` | How many times to hold the real zones. Defaults to just enough for the zone count |
| `--archive ID` | Which archive to build, `turbowarp-hfr` by default |
| `--max-old-space-mb N` | Node heap limit for the build, 20000 by default |
| `--copy-frame-cache` | Copies your frame cache in so the build skips cold PNG work. Your own cache isn't changed |

Two files land in the stage folder. `isolated-build.json` has the paths, hash, total time and peak memory. The other commands read it through `--isolated-root`. `build-stages.json` has the time and peak memory of each build stage, Python processes included. Memory is sampled every 500 ms, so a very short stage can have no peak. Each peak is an absolute value, so don't add them up.

### What the copies do and don't show

- Each copy gets its own costumes, so image cost grows with the zone count.
- Music, effects and menu sprites are shared by all zones (`MEDIA_UNION_TARGETS` in [multi_zone.py](../build/multi_zone.py)). The synthetic build says nothing about the audio cost of 14 different soundtracks.
- Each copy's own stage lists get new ids, and their values are rotated by the copy number minus one. Without that, the merge would reuse whole tables and the result would look too small. Shared engine lists stay shared.
- Copies aren't meant to be played. Measure frames in an original zone.

With separate tables, the 14-zone build needs 9,552,452 slots. That is why the large-project ceiling is 10,000,000 ([BUILD_LIMITS](../NOTES.md#build_limits)).

## Measure size only

This doesn't open a browser.

```sh
node tools/capacity/capacity.ts budget \
  --isolated-root /tmp/msis3-capacity-14z \
  --label "14 zones" \
  --out /tmp/msis3-capacity-14z/reports
```

`--isolated-root` finds the archive, workspace and receipts by itself. You can also name them, as long as all three come from the same build:

```sh
node tools/capacity/capacity.ts budget \
  --artifact /path/to/multi-turbowarp-hfr.sb3 \
  --workspace /path/to/generated/turbowarp-hfr \
  --receipts /path/to/evidence/builds/HASH \
  --label "6 zones" \
  --out /tmp/msis3-capacity-6z/reports
```

`HASH` is the start of the archive's own hash. `--receipts` is required when you give both an archive and a workspace. The tool checks the receipts against the archive before the heavy work. An archive alone has an unknown zone count.

- `--no-vm-heap` skips the Node `scratch-vm` memory measurement.
- `--no-admission` skips the toolkit's own check of the archive. It only works with `budget`, and it also skips the memory measurement, which needs that check.

## Measure loading and frame times

```sh
node tools/capacity/capacity.ts hfr \
  --isolated-root /tmp/msis3-capacity-14z \
  --rates 60,120,144,240 \
  --display physical \
  --headed \
  --scene play \
  --zone-index 1 \
  --act 1 \
  --out /tmp/msis3-capacity-14z/hfr-physical
```

This full sweep needs a visible browser on a 240 Hz monitor with hardware acceleration. On a slower monitor, leave out the rates above its refresh rate. Physical mode refuses those rates, and any below 60 Hz that the monitor doesn't run at, before it loads anything.

On a machine without a display, use `--display synthetic` and leave out `--headed`. To mix both in one run, use `--display auto --headed` or add `--allow-synthetic-fallback` to physical mode.

`measure` takes the same options and runs `budget` and `hfr` together:

```sh
node tools/capacity/capacity.ts measure \
  --isolated-root /tmp/msis3-capacity-14z \
  --rates 60,120,144,240 \
  --display auto \
  --out /tmp/msis3-capacity-14z/combined
```

If the toolkit refuses the archive, `hfr` stops. `measure` still writes the budgets but skips the browser.

| Flag | Meaning |
| --- | --- |
| `--rates` | Target rates in Hz, whole numbers from 15 to 480 |
| `--warm-runs N` | Repeat loads in the same browser, 1 by default |
| `--warmup-ms`, `--sample-ms` | Warmup and measuring time per rate, 1500 and 5000 by default |
| `--load-timeout-ms` | Limit for each load and compile, 600000 by default. A timeout gives no frame or cache result |
| `--load-diagnostics` | Adds detail about reading the archive. Don't compare these load times with normal runs |
| `--display` | `auto`, `physical` or `synthetic` |
| `--scene`, `--zone-index`, `--act`, `--character` | What to play. `--scene title` measures the title screen |
| `--hold-key` | Key held while measuring, `ArrowRight` by default, or `none` |
| `--resolution` | Canvas height in pixels, 720 by default |
| `--swiftshader` | Software rendering, with no GPU |

`--help` lists the rest.

### How frames are scheduled

Each rate records how it was scheduled, so physical and synthetic results never get mixed up.

| `schedulingMode` | When | What it shows |
| --- | --- | --- |
| `display-raf` | A visible browser on a monitor within 3% of the target rate | Real browser frame timing |
| `display-raf-paced` | A visible browser on a faster monitor, for targets from 60 to 240 Hz | The frame limit players use, from the shared [frame pacer](../../web/display.ts) |
| `synthetic-interval` | No display, `--display synthetic`, or a target below 60 Hz or above the monitor's rate | The cost of each step, without a real display |

Synthetic runs use a timer with whole milliseconds. Requests for 60, 120, 144 and 240 Hz really run near 62.5, 125, 166.7 and 250 Hz. All of those miss the 3% tolerance, so they never enter a frame comparison. Read `effectiveHz` next to `targetHz`, and check `rateMatched`.

Browser frame callbacks show when the browser drew, not what the panel showed.

### How a rate is measured

The tool resets the project, enters the scene and warms up. It then resets, enters the scene again and measures. Every rate has to begin from the same `startState`, or the run fails. That way a later rate doesn't measure a later part of the level.

While it moves through the menus, project time advances by one 60 Hz tick per step. The real clock is back before the warmup and the measurement. Turbo mode stays off.

### How loads are measured

- **Cold load:** a new browser context with an empty cache. A short display check starts the browser first, so browser startup isn't part of the time.
- **Warm load:** a new page in the same context after the last page closes.

A warm load isn't always a cache hit. `transfer` tells you what happened: `no-request` came from the local cache, `revalidated` got a 304 with no body, and `full` downloaded the archive again.

### Memory

Reports include the JavaScript heap and the memory of all browser processes, split into browser, renderer, GPU process and other. On Linux the footprint is `Pss` plus `SwapPss`. If a process doesn't report those, the table says `RSS fallback` instead of mixing two kinds of number.

GPU numbers come from `nvidia-smi` or Linux DRM when available. They cover the whole GPU, not just the browser.

## Compare two reports

```sh
node tools/capacity/capacity.ts compare \
  --base /tmp/msis3-capacity-6z/reports/capacity-report.json \
  --target /tmp/msis3-capacity-14z/reports/capacity-report.json \
  --out /tmp/msis3-capacity-diff
```

Size differences are always listed. Load and frame times are only compared when the two runs match:

- All timings need the same scene and player settings, archive settings, display environment and `--load-diagnostics` setting.
- Load times also need the same kind of `transfer`.
- Each rate also needs the same start state, scheduling, canvas and window size, warmup and measuring time. Both runs must have reached the target rate.

Everything left out is listed in `excludedTrials` with the reason.

## Read a budget

- A cost under 80% of its limit is `ok`, 80% to 100% is `warn` and more is `over`.
- Limits come from `COMPILE_LIMITS` and `BUILD_LIMITS` in [limits.mjs](../core/limits.mjs) and the toolkit's selected profile. If the toolkit refuses an archive, the report keeps its stage, code and message next to the measurements.
- Scripts and procedures count together against the script limit.
- Media is reported both as records and as distinct files. The report names the real audio format, because TurboWarp archives hold FLAC data labeled `mp3`.
- Static memory estimates textures, decoded images, 48 kHz audio and encoded sounds. The per-block heap number is an average.

## Exported web players

[web-load.ts](web-load.ts) measures exported players instead of an archive. By default it times a cold start until the game is playable. With `--frames --headed` it counts missed frames in each act.

```sh
node tools/capacity/web-load.ts --export old=DIR --export new=DIR --out DIR
```

Give one or two exports, each with its own label.

## Files

| File | Job |
| --- | --- |
| [capacity.ts](capacity.ts) | Commands, the separate build and the report |
| [capacity-inputs.ts](capacity-inputs.ts) | Checks paths, receipts and hashes |
| [capacity-budget.ts](capacity-budget.ts) | Workspace, archive, media, list and memory costs |
| [capacity-hfr.ts](capacity-hfr.ts) | Browser runs, process memory, GPU numbers and the choice of scheduling |
| [capacity-browser.ts](capacity-browser.ts) | The code that runs inside the page |
| [capacity-rates.ts](capacity-rates.ts) | Rate limits, the 3% tolerance and scene entry |
| [capacity-comparison.ts](capacity-comparison.ts) | Decides which runs can be compared |
| [capacity-format.ts](capacity-format.ts) | Markdown tables |
| [capacity-types.ts](capacity-types.ts) | Report types |
