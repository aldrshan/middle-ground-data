"""Simplified state outlines for the app's trip planner (T1c).

Geofabrik cuts each state extract with a .poly outline (the state plus a
small buffer). The app uses these outlines to pick which states' files a
trip needs, so they describe exactly the area each graph covers.

  python tools/outlines.py <cache dir> <out.json> [tolerance degrees, default 0.01]

Writes {"format": 1, "states": {state: [ring, ...]}} where a ring is a flat
list [lon0, lat0, lon1, lat1, ...] rounded to 3 decimals. Holes are dropped:
a trip picks a state if it comes near any of its outer rings.
"""

import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from states import STATES  # noqa: E402

URL = 'https://download.geofabrik.de/north-america/us/{}.poly'


def fetch(state, cache):
    path = os.path.join(cache, f'{state}.poly')
    if not os.path.exists(path):
        for attempt in range(5):
            try:
                urllib.request.urlretrieve(URL.format(state), path + '.part')
                os.replace(path + '.part', path)
                break
            except OSError:
                if attempt == 4:
                    raise
                time.sleep(10 * (attempt + 1))
        time.sleep(1)  # go easy on Geofabrik
    return path


def parse_poly(path):
    rings, ring, hole = [], None, False
    with open(path, encoding='utf-8') as f:
        lines = [l.strip() for l in f if l.strip()]
    for line in lines[1:]:
        if line == 'END':
            if ring is not None:
                if not hole:
                    rings.append(ring)
                ring = None
            continue
        if ring is None:
            hole = line.startswith('!')
            ring = []
            continue
        lon, lat = (float(x) for x in line.split()[:2])
        ring.append((lon, lat))
    return rings


def simplify(pts, tol):
    """Douglas-Peucker on an open polyline, iterative."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (x1, y1), (x2, y2) = pts[a], pts[b]
        dx, dy = x2 - x1, y2 - y1
        n2 = dx * dx + dy * dy
        best, idx = -1.0, -1
        for i in range(a + 1, b):
            x, y = pts[i]
            if n2 == 0:
                d = (x - x1) ** 2 + (y - y1) ** 2
            else:
                t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / n2))
                d = (x - x1 - t * dx) ** 2 + (y - y1 - t * dy) ** 2
            if d > best:
                best, idx = d, i
        if best > tol * tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def main():
    cache, out = sys.argv[1], sys.argv[2]
    tol = float(sys.argv[3]) if len(sys.argv) > 3 else 0.01
    os.makedirs(cache, exist_ok=True)
    result, points = {}, 0
    for s in STATES:
        rings = []
        for ring in parse_poly(fetch(s, cache)):
            r = simplify(ring, tol)
            if len(r) >= 4:
                rings.append([round(v, 3) for p in r for v in p])
                points += len(r)
        result[s] = rings
    with open(out, 'w', encoding='utf-8') as f:
        json.dump({'format': 1, 'source': 'Geofabrik extract outlines, simplified', 'states': result},
                  f, separators=(',', ':'))
    print(f'{len(result)} states, {points} points, {os.path.getsize(out)} bytes -> {out}')


if __name__ == '__main__':
    main()
