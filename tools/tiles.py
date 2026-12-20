"""Map tiles for the app's map view (T6b): helpers for `pmtiles extract`.

Each state's tile file is cut from the newest Protomaps daily planet build
(basemap schema 4.x) with range requests, so nothing big is downloaded:

  python tools/tiles.py planet                    # prints the planet's URL
  python tools/tiles.py region in.poly region.geojson
  pmtiles extract <planet URL> <state>-map.pmtiles --region=region.geojson --maxzoom=12

  python tools/tiles.py overview overview.geojson
  pmtiles extract <planet URL> us-overview.pmtiles --region=overview.geojson --maxzoom=7

The region is the Geofabrik .poly the road build uses (the state plus a
buffer of a few km), so neighbouring states' tile files overlap at the line.
Holes are dropped, as in outlines.py. The overview covers the 50 states and
DC at low zoom, for zoomed-out views (Alaska's Aleutians cross the 180th
meridian, so they get a second box east of it).

Tiles are © OpenStreetMap contributors (ODbL), built by Protomaps.
"""

import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from outlines import parse_poly, simplify  # noqa: E402

BUILDS = 'https://build-metadata.protomaps.dev/builds.json'
PLANET = 'https://build.protomaps.com/{}'
SCHEMA = '4.'  # the app's map theme is the Protomaps v4 one

# lon/lat boxes: contiguous US, Alaska west to 180, the Aleutians past 180, Hawaii.
OVERVIEW_BOXES = [
    (-125.0, 24.3, -66.8, 49.5),
    (-180.0, 51.0, -129.9, 71.6),
    (172.0, 51.0, 180.0, 53.2),
    (-160.6, 18.8, -154.7, 22.4),
]


def planet():
    # The server refuses Python's default User-Agent (403).
    req = urllib.request.Request(BUILDS, headers={'User-Agent': 'middle-ground-data-build'})
    with urllib.request.urlopen(req, timeout=60) as r:
        builds = json.load(r)
    good = [b for b in builds if str(b.get('version', '')).startswith(SCHEMA) and b['key'].endswith('.pmtiles')]
    if not good:
        sys.exit(f'no planet build with schema {SCHEMA}x in {BUILDS}')
    newest = max(good, key=lambda b: b['key'])
    return PLANET.format(newest['key']), newest['version']


def ring_coords(ring):
    pts = [list(p) for p in ring]
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    return [pts]


def region(poly, tol=0.005):
    polys = []
    for ring in parse_poly(poly):
        r = simplify(ring, tol)
        if len(r) >= 3:
            polys.append(ring_coords(r))
    if not polys:
        sys.exit(f'no outline in {poly}')
    return {'type': 'MultiPolygon', 'coordinates': polys}


def overview():
    polys = [ring_coords([(w, s), (e, s), (e, n), (w, n)]) for w, s, e, n in OVERVIEW_BOXES]
    return {'type': 'MultiPolygon', 'coordinates': polys}


def write(geom, out):
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(geom, f, separators=(',', ':'))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'planet':
        url, version = planet()
        print(f'planet={url}')
        print(f'schema={version}')
    elif cmd == 'region' and len(sys.argv) == 4:
        write(region(sys.argv[2]), sys.argv[3])
    elif cmd == 'overview' and len(sys.argv) == 3:
        write(overview(), sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
