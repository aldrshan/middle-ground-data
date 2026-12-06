"""T1c check: join state graphs on identical node coordinates and compare
car times with a reference graph built from the combined extracts.
usage: check_join.py ref.mgr state1.mgr state2.mgr ...
(ref.mgr from tools/ref_build.py; "-" skips the reference)"""
import sys, struct, time
import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

def read_mgr(p):
    b = open(p, 'rb').read()
    assert b[:4] == b'MGR1'
    _, n, e = struct.unpack_from('<III', b, 4)
    o = 16
    def take(dt, k):
        nonlocal o
        a = np.frombuffer(b, dtype=dt, count=k, offset=o); o += a.nbytes; return a
    lat = take('<i4', n); lon = take('<i4', n); first = take('<u4', n + 1)
    dst = take('<u4', e); ln = take('<u2', e); car = take('u1', e); bike = take('u1', e); foot = take('u1', e)
    src = np.repeat(np.arange(n, dtype=np.uint32), np.diff(first).astype(np.int64))
    return dict(lat=lat, lon=lon, src=src, dst=dst, len=ln, car=car)

def merge(gs):
    keys = np.concatenate([(g['lat'].astype(np.int64) << 32) | (g['lon'].astype(np.int64) & 0xffffffff) for g in gs])
    uniq, inv = np.unique(keys, return_inverse=True)
    total = len(keys)
    print(f'merge: {total} nodes in, {len(uniq)} unique, {total - len(uniq)} joined')
    off = 0; src = []; dst = []; ln = []; car = []
    for g in gs:
        m = inv[off:off + len(g['lat'])]; off += len(g['lat'])
        src.append(m[g['src']]); dst.append(m[g['dst']]); ln.append(g['len']); car.append(g['car'])
    lat = (uniq >> 32).astype(np.int32); lon = (uniq & 0xffffffff).astype(np.uint32).view(np.int32)
    return dict(lat=lat, lon=lon, src=np.concatenate(src), dst=np.concatenate(dst), len=np.concatenate(ln), car=np.concatenate(car))

def car_matrix(g):
    ok = g['car'] > 0
    sec = g['len'][ok] / 10.0 / (g['car'][ok] / 3.6)
    n = len(g['lat'])
    # duplicate parallel edges: csr sums them, so keep the minimum first
    s, d, w = g['src'][ok].astype(np.int64), g['dst'][ok].astype(np.int64), sec
    k = s * n + d
    order = np.lexsort((w, k)); k, w = k[order], w[order]
    keep = np.r_[True, k[1:] != k[:-1]]
    k, w = k[keep], w[keep]
    m = csr_matrix((w, (k // n, k % n)), shape=(n, n))
    has = np.zeros(n, bool); has[g['src'][ok]] = True
    nodes = np.nonzero(has)[0]
    kx = np.cos(np.radians(33.5))
    tree = cKDTree(np.c_[g['lat'][nodes] / 1e6, g['lon'][nodes] / 1e6 * kx])
    return m, nodes, tree, kx

def snap(ctx, lat, lon):
    m, nodes, tree, kx = ctx
    return nodes[tree.query([lat, lon * kx])[1]]

PAIRS = {
    'Atlanta -> Columbia SC': ((33.7490, -84.3880), (34.0007, -81.0348)),
    'Augusta GA -> Aiken SC': ((33.4735, -82.0105), (33.5604, -81.7196)),
    'Savannah -> Hilton Head': ((32.0809, -81.0912), (32.2163, -80.7526)),
    'Athens GA -> Greenville SC': ((33.9519, -83.3576), (34.8526, -82.3940)),
    'Atlanta -> Charleston': ((33.7490, -84.3880), (32.7765, -79.9311)),
    'Atlanta -> Charlotte': ((33.7490, -84.3880), (35.2271, -80.8431)),
    'Asheville -> Greenville SC': ((35.5951, -82.5515), (34.8526, -82.3940)),
    'Raleigh -> Atlanta': ((35.7796, -78.6382), (33.7490, -84.3880)),
}

def times(g, label):
    ctx = car_matrix(g)
    out = {}
    for name, (a, b) in PAIRS.items():
        s, t = snap(ctx, *a), snap(ctx, *b)
        d = dijkstra(ctx[0], indices=s, min_only=True)[t]
        out[name] = d / 60
    return out

t0 = time.time()
parts = [read_mgr(p) for p in sys.argv[2:]]
merged = merge(parts)
m = times(merged, 'merged')
r = times(read_mgr(sys.argv[1]), 'ref') if sys.argv[1] != '-' else {k: float('nan') for k in m}
print(f'{"pair":30} {"ref min":>8} {"joined":>8} {"diff":>6}')
for k in PAIRS:
    print(f'{k:30} {r[k]:8.1f} {m[k]:8.1f} {m[k] - r[k]:6.1f}')
print(f'{time.time() - t0:.0f}s')
