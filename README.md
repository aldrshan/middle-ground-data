# Middle Ground data

Region data files for the Middle Ground app, published as GitHub releases so the app can download them without signing in. This repo holds data only; the app's code lives elsewhere.

## What's here

Each release carries per-state files, built monthly from OpenStreetMap extracts:

| File | What |
|---|---|
| `<state>-graph.mgr` | Road graph used to compute travel times on the phone |
| `<state>-places.jsonl.gz` | Index of places (food, parks, pharmacies and so on) |

| `manifest.json` | Release tag, and for each state its bounding box and each file's size and SHA-256 |

The app reads `https://github.com/aldrshan/middle-ground-data/releases/latest/download/manifest.json`, then downloads the files from that release.

## How it's built

`.github/workflows/build.yml` runs on the 3rd of each month. One job per state (8 at a time, to go easy on Geofabrik) downloads the Geofabrik extract and runs `tools/build_region.py`; when every state has built, a final job writes `manifest.json` and publishes the release as latest. If any state fails, nothing is published and the previous release stays latest.

Run it by hand from the Actions tab ("Run workflow"), with a comma-separated list of states (blank = all) and a publish mode:

- `test` (default): a pre-release. It never becomes latest, so the app ignores it.
- `none`: build only; the files stay as workflow artifacts for 3 days.
- `release`: publishes as latest.

To build one state locally: `pip install -r tools/requirements.txt`, then `python tools/build_region.py georgia-latest.osm.pbf out/georgia`. The graph file format is documented at the top of the script.

## License and attribution

The data is derived from OpenStreetMap: © OpenStreetMap contributors, available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). See https://www.openstreetmap.org/copyright.
