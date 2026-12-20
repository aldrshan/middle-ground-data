"""Writes manifest.json for a release, from the built files in a folder.

  python tools/manifest.py dist <release tag>

The folder holds <state>-graph.mgr, <state>-graph.mgr.gz (gzip -k),
<state>-places.jsonl.gz and <state>-report.json for each state, and
us-highways.mgr, the national highway map (T1e; listed under "highways").
The app reads the manifest from
https://github.com/aldrshan/middle-ground-data/releases/latest/download/manifest.json
then downloads each file from the tagged release and checks its size and
SHA-256.

Format 2 (T1f): the release carries each graph gzipped only. Its entry
describes the .gz file, plus "unpacked": the size and SHA-256 of graph.mgr,
which the app checks after unpacking. Apps that read only format 1 can't
download from a format 2 release (the user chose a clean switch).

Map tiles (T6b, still format 2): when the folder holds <state>-map.pmtiles,
the state gets an optional "map" entry (name, bytes, sha256, plus the
file's minzoom and maxzoom), and us-overview.pmtiles, the low-zoom
whole-US map, goes under "overview". App builds from before T6c ignore
both keys. Tile files are compressed inside, so they're not gzipped.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

FORMAT = 2  # bump when the manifest's shape changes


def describe(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return {'name': os.path.basename(path), 'bytes': os.path.getsize(path), 'sha256': h.hexdigest()}


def describe_tiles(path):
    """describe() plus the zoom range from the PMTiles v3 header."""
    with open(path, 'rb') as f:
        header = f.read(127)
    if len(header) < 127 or header[:7] != b'PMTiles' or header[7] != 3:
        sys.exit(f'{path} is not a PMTiles v3 file')
    entry = describe(path)
    entry['minzoom'], entry['maxzoom'] = header[100], header[101]
    return entry


def main():
    folder, tag = sys.argv[1], sys.argv[2]
    states = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith('-report.json'):
            continue
        state = name[:-len('-report.json')]
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            report = json.load(f)
        raw = os.path.join(folder, f'{state}-graph.mgr')
        if not os.path.exists(raw + '.gz'):
            sys.exit(f'{state}: {raw}.gz is missing (gzip -k the graph first)')
        graph = describe(raw + '.gz')
        unpacked = describe(raw)
        graph['unpacked'] = {'bytes': unpacked['bytes'], 'sha256': unpacked['sha256']}
        states[state] = {
            'bbox': report['bbox'],
            'graph': graph,
            'places': describe(os.path.join(folder, f'{state}-places.jsonl.gz')),
            'nodes': report['nodes'],
            'places_count': report['places'],
        }
        tiles = os.path.join(folder, f'{state}-map.pmtiles')
        if os.path.exists(tiles):
            states[state]['map'] = describe_tiles(tiles)
    if not states:
        sys.exit('no states found in ' + folder)
    manifest = {
        'format': FORMAT,
        'tag': tag,
        'built': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'attribution': '© OpenStreetMap contributors, ODbL',
        'states': states,
    }
    hw = os.path.join(folder, 'us-highways.mgr')
    if os.path.exists(hw):
        manifest['highways'] = describe(hw)
    overview = os.path.join(folder, 'us-overview.pmtiles')
    if os.path.exists(overview):
        manifest['overview'] = describe_tiles(overview)
    maps = sum('map' in s for s in states.values())
    if maps and maps != len(states):
        sys.exit(f'only {maps} of {len(states)} states have a map file')
    with open(os.path.join(folder, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=1, ensure_ascii=False)
    print(f'manifest: {len(states)} states, {maps} map files, overview {"yes" if "overview" in manifest else "no"}')


if __name__ == '__main__':
    main()
