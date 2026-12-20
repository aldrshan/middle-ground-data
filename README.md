# Middle Ground data

Region data files for the Middle Ground app, published as GitHub releases so the app can download them without signing in. This repo holds data only; the app's code lives elsewhere.

## What's here

Each release carries per-state files, built monthly from OpenStreetMap extracts:

| File | What |
|---|---|
| `<state>-graph.mgr.gz` | Road graph used to compute travel times on the phone, gzipped (about half the size; the app unpacks it once). Releases before manifest format 2 carry it as plain `<state>-graph.mgr`. |
| `<state>-places.jsonl.gz` | Index of places (food, parks, pharmacies and so on) |
| `<state>-map.pmtiles` | Map tiles for the state's outline, zoom 0–12 (Protomaps basemap, schema 4), for the map view. Georgia is about 44 MB. Already compressed inside, so not gzipped. |
| `us-highways.mgr` | National highway map: motorway, trunk and primary roads of all states in one graph. The app ships it built in. |
| `us-overview.pmtiles` | Low-zoom map of all 50 states and DC (zoom 0–7, about 23 MB) for zoomed-out views. |
| `manifest.json` | Format 2: release tag, for each state its bounding box and each file's size and SHA-256 (the graph's also unpacked, under `unpacked`; the tile file under `map`, with its `minzoom` and `maxzoom`), the highway map under `highways` and the overview under `overview` |

The app reads `https://github.com/aldrshan/middle-ground-data/releases/latest/download/manifest.json`, then downloads the files from that release.

## How it's built

`.github/workflows/build.yml` runs on the 3rd of each month. One job per state (8 at a time, to go easy on Geofabrik) downloads the Geofabrik extract and its `.poly` outline and runs `tools/build_region.py` twice on it: once in full, once with `--highways` for major roads only. A join job merges the 51 highway pieces into `us-highways.mgr` (`tools/join_highways.py`). Each state job also cuts its map tiles from the newest [Protomaps](https://protomaps.com) daily planet build with `pmtiles extract`, using the same `.poly` outline (`tools/tiles.py` turns it into GeoJSON), and an overview job cuts `us-overview.pmtiles`; the planet build is picked once per run, so every file matches. The top zoom is `MAP_MAXZOOM` in the workflow. When every state, the join and the overview have built, a final job writes `manifest.json` and publishes the release as latest. If any state fails, nothing is published and the previous release stays latest.

Run it by hand from the Actions tab ("Run workflow"), with a comma-separated list of states (blank = all) and a publish mode:

- `test` (default): a pre-release. It never becomes latest, so the app ignores it.
- `none`: build only; the files stay as workflow artifacts for 3 days.
- `release`: publishes as latest.

Old releases are deleted automatically. After each full release (monthly or `release` by hand), `tools/prune_releases.py` keeps the newest two full releases and deletes older ones with their tags, and deletes test pre-releases older than 14 days. It deletes nothing if fewer than two full releases exist or if the new one isn't latest. Phones only download from the latest release, and states already on a phone don't need their release any more. To see what it would delete: `python tools/prune_releases.py --dry-run` (needs `gh`). Tests: `python -m unittest tools/test_prune_releases.py`.

To build one state locally: `pip install -r tools/requirements.txt`, then `python tools/build_region.py georgia-latest.osm.pbf out/georgia georgia.poly`. The graph file format is documented at the top of the script.

The app joins neighboring states' graphs on the nodes their files share: Geofabrik's extracts keep every way that crosses the state line whole, so its end nodes appear in both files. The outline matters for that. The build closes roads outside the main connected network, but a one-way carriageway that crosses the line dead-ends in the extract, so with the outline the build keeps such stubs open.

`tools/outlines.py` makes the simplified state outlines the app ships (`assets/state_outlines.json` in the app repo) to choose which states a trip needs. Re-run it only if Geofabrik changes its outlines.

## License and attribution

The data is derived from OpenStreetMap: © OpenStreetMap contributors, available under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/). See https://www.openstreetmap.org/copyright. The map tiles are built by [Protomaps](https://protomaps.com) from the same OpenStreetMap data.
