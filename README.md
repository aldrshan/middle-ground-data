# Middle Ground data

Region data files for the Middle Ground app, published as GitHub releases so the app can download them without signing in. This repo holds data only; the app's code lives elsewhere.

## What's here

Each release carries per-state files, built monthly from OpenStreetMap extracts:

| File | What |
|---|---|
| `<state>-graph.mgr` | Road graph used to compute travel times on the phone |
| `<state>-places.jsonl.gz` | Index of places (food, parks, pharmacies and so on) |

No releases yet: the build is being set up.

## License and attribution

The data is derived from OpenStreetMap: © OpenStreetMap contributors, available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). See https://www.openstreetmap.org/copyright.
