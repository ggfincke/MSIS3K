# Combined campaign

[The manifest](manifest.json) sets the order of the six zones. Edit a fight, object or level in the zone that owns it. Start here when a problem appears during a handoff between zones.

| From | To | Replay |
| --- | --- | --- |
| [Angel Island](../angel-island/README.md) | Hydrocity | [Fall into Act 1](tapes/aiz2-fall-into-hcz1.json) |
| [Hydrocity](../hydrocity/README.md) | Marble Garden | [Geyser exit](tapes/hcz2-clear-into-mgz1.json) |
| [Marble Garden](../marble-garden/README.md) | Carnival Night | [Act 2 clear](tapes/mgz2-clear-into-cnz1.json) |
| [Carnival Night](../carnival-night/README.md) | IceCap | [Cannon launch](tapes/cnz2-cannon-into-icz1.json) |
| [IceCap](../icecap/README.md) | [Launch Base](../launch-base/README.md) | [Snow pile exit](tapes/icz2-exit-into-lbz1.json) |

## Play or replay

Run these from the project root on a checkout with the [private inputs](../../README.md#authorized-local-development) restored. The play command starts the local server. Stop it with Ctrl+C when you finish.

```sh
npm run build:multi
npm run play:multi
```

To check a handoff automatically, run a [tape](../../tools/README.md#observe-and-compare-builds) after building.

```sh
npm run observe -- --zone multi --tape zones/multi/tapes/aiz2-fall-into-hcz1.json
```

[Zone select](tapes/zone-select.json) checks menu navigation. [IceCap reentry](tapes/icecap-carnival-reentry.json) checks leaving a zone and coming back. The [gate settings](tapes/gate.json) control comparisons with standalone builds.

## How the zones fit together

[The build entry](index.py) exposes the manifest. [The Node tool](../../tools/build/multi-zone.mjs) collects the zone data. [The Python merger](../../tools/build/multi_zone.py) combines sprites and scripts and controls which state survives a zone change. The [engine guide](../../engine/README.md#manifest) describes the shared state.
