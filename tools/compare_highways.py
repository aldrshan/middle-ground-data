"""T1d spike: compare midpoints and travel times computed on
  full    every corridor state in full detail (what the app does today, T1c)
  hw+ends the national highway graph plus the full states of the two start points
  hw+3    the same plus the full state of the midpoint found by hw+ends
  hw      the highway graph alone (the app's no-state-data case)

Usage:
  python tools/compare_highways.py <us-highways.mgr> <dir with <state>-graph.mgr> <dir with <state>.poly> [pair filter]

Mirrors the app (lib/services/graph_travel_time_service.dart and
lib/core/midpoint_finder.dart): snap to the nearest car-usable node within
5 km, add the snap distance at 25 km/h, search up to 480 minutes, and find
the midpoint by 9 samples on the straight line, sign change, then bisection.
Graphs are joined by merging nodes with identical coordinates, which is the
same as the app's zero-cost links.
"""

import math
import os
import sys
import time

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_region import outside_poly  # noqa: E402
from join_highways import read_mgr  # noqa: E402

PAIRS = {
    'Dallas GA -> Oscoda MI': ((33.9237, -84.8408), (44.4203, -83.3305),
                               ['georgia', 'alabama', 'tennessee', 'kentucky', 'north-carolina', 'ohio', 'michigan']),
    'Atlanta -> Charlotte': ((33.7490, -84.3880), (35.2271, -80.8431),
                             ['georgia', 'south-carolina', 'north-carolina']),
    'Athens GA -> Greenville SC': ((33.9519, -83.3576), (34.8526, -82.3940),
                                   ['georgia', 'south-carolina']),
    'Atlanta -> Marietta (in-state)': ((33.7490, -84.3880), (33.9526, -84.5499), ['georgia']),
}
MAX_S = int(os.environ.get("MAX_MIN", "480")) * 60
ACCESS_KMH = 25.0
SNAP_KM = float(os.environ.get("SNAP_KM", "5"))
R_KM = 6371.0


def xyz(lat, lon):
    la, lo = np.radians(lat), np.radians(lon)
    return np.c_[np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)] * R_KM


class Net:
    def __init__(self, paths):
        t0 = time.time()
        parts = [read_mgr(p) for p in paths]
        keys = np.concatenate([(la.astype(np.int64) << 32) | (lo.astype(np.int64) & 0xffffffff)
                               for la, lo, *_ in parts])
        uniq, inv = np.unique(keys, return_inverse=True)
        src, dst, sec = [], [], []
        off = 0
        for la, _, s, d, l, c in parts:
            m = inv[off:off + len(la)]
            off += len(la)
            ok = c > 0
            src.append(m[s[ok]])
            dst.append(m[d[ok]])
            sec.append(l[ok] * 0.36 / c[ok])
        src, dst, sec = (np.concatenate(x) for x in (src, dst, sec))
        n = len(uniq)
        # csr sums parallel edges: keep the fastest of each pair first.
        k = src * n + dst
        order = np.lexsort((sec, k))
        k, sec = k[order], sec[order]
        keep = np.r_[True, k[1:] != k[:-1]]
        k, sec = k[keep], sec[keep]
        self.m = csr_matrix((sec, (k // n, k % n)), shape=(n, n))
        lat = (uniq >> 32).astype(np.int32) / 1e6
        lon = (uniq & 0xffffffff).astype(np.uint32).view(np.int32) / 1e6
        out_ok = np.zeros(n, bool)
        out_ok[k // n] = True
        in_ok = np.zeros(n, bool)
        in_ok[k % n] = True
        p = xyz(lat, lon)
        self.out_nodes, self.in_nodes = np.nonzero(out_ok)[0], np.nonzero(in_ok)[0]
        self.out_tree, self.in_tree = cKDTree(p[self.out_nodes]), cKDTree(p[self.in_nodes])
        self.trees = {}
        self.nodes, self.edges = n, len(sec)
        self.load_s = time.time() - t0

    def snap(self, lat, lon, outgoing):
        tree, nodes = (self.out_tree, self.out_nodes) if outgoing else (self.in_tree, self.in_nodes)
        d, i = tree.query(xyz(np.array([lat]), np.array([lon]))[0])
        return (nodes[i], d) if d <= SNAP_KM else None

    def minutes(self, a, b):
        fa = self.snap(*a, True)
        tb = self.snap(*b, False)
        if fa is None or tb is None:
            return None
        if fa[0] not in self.trees:
            self.trees[fa[0]] = dijkstra(self.m, indices=fa[0], limit=MAX_S)
        s = self.trees[fa[0]][tb[0]]
        if not math.isfinite(s):
            return None
        return (s + (fa[1] + tb[1]) / ACCESS_KMH * 3600) / 60


def interp(a, b, t):
    return a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t


def midpoint(net, a, b, samples=8, iters=12, tol=0.5):
    reach = []
    for i in range(samples + 1):
        t = i / samples
        p = interp(a, b, t)
        ta, tb = net.minutes(a, p), net.minutes(b, p)
        if ta is not None and tb is not None:
            reach.append((t, p, ta, tb))
    for lo, hi in zip(reach, reach[1:]):
        if lo[2] - lo[3] < 0 <= hi[2] - hi[3]:
            best = lo if abs(lo[2] - lo[3]) <= abs(hi[2] - hi[3]) else hi
            for _ in range(iters):
                if abs(best[2] - best[3]) <= tol:
                    break
                t = (lo[0] + hi[0]) / 2
                p = interp(a, b, t)
                ta, tb = net.minutes(a, p), net.minutes(b, p)
                if ta is None or tb is None:
                    break
                mid = (t, p, ta, tb)
                if abs(ta - tb) < abs(best[2] - best[3]):
                    best = mid
                if ta - tb < 0:
                    lo = mid
                else:
                    hi = mid
            return best
    return None


def km(p, q):
    return float(np.linalg.norm(xyz(np.array([p[0]]), np.array([p[1]]))
                                - xyz(np.array([q[0]]), np.array([q[1]]))))


def main():
    hw, graphs, polys = sys.argv[1], sys.argv[2], sys.argv[3]
    names = sorted({s for *_, st in PAIRS.values() for s in st})
    outlines = {s: outside_poly(os.path.join(polys, f'{s}.poly')) for s in names}

    def state_of(p):
        for s, out in outlines.items():
            if not out(np.array([p[1]]), np.array([p[0]]))[0]:
                return s
        return None

    def gpath(s):
        return os.path.join(graphs, f'{s}-graph.mgr')

    def mb(paths):
        return sum(os.path.getsize(p) for p in paths) / 1e6

    print(f'{"pair":32} {"setup":8} {"states":36} {"MB":>5} {"load s":>6} {"mid s":>6} '
          f'{"A->B min":>8} {"mid A":>6} {"mid B":>6} {"mid km off":>10}')
    only = sys.argv[4].lower() if len(sys.argv) > 4 else ''
    for name, (a, b, corridor) in PAIRS.items():
        if only not in name.lower():
            continue
        ends = sorted({state_of(a), state_of(b)})
        rows = []
        setups = [('full', [gpath(s) for s in corridor], corridor),
                  ('hw+ends', [hw] + [gpath(s) for s in ends], ['US hw'] + ends),
                  ('hw', [hw], ['US hw'])]
        ref = None
        i = 0
        while i < len(setups):
            label, paths, states = setups[i]
            net = Net(paths)
            t0 = time.time()
            r = midpoint(net, a, b)
            ab = net.minutes(a, b)
            mid_s = time.time() - t0
            off = km(r[1], ref[1]) if (r and ref) else 0.0
            if label == 'full':
                ref = r
            if label == 'hw+ends' and r:
                ms = state_of(r[1])
                if ms and ms not in ends:
                    setups.insert(i + 1, ('hw+3', paths + [gpath(ms)], states + [ms]))
            print(f'{name:32} {label:8} {",".join(states):36} {mb(paths):5.0f} {net.load_s:6.1f} {mid_s:6.1f} '
                  f'{ab if ab else float("nan"):8.1f} '
                  f'{r[2] if r else float("nan"):6.1f} {r[3] if r else float("nan"):6.1f} {off:10.1f}',
                  flush=True)
            del net
            i += 1


if __name__ == '__main__':
    main()
