"""Join per-state highway graphs (build_region.py --highways) into one
national highway graph (T1d spike in the app repo).

Usage:
  python tools/join_highways.py out/us-highways.mgr dist/*-graph.mgr

Nodes with identical coordinates become one node: Geofabrik's extracts keep
ways that cross a state line whole, so those ways and their end nodes are in
both states' files. Duplicate edges are dropped, the islands left over (state
line stubs that join nothing, networks under MIN_NETWORK nodes) are pruned, closed edges and unused nodes are
removed, and the result is written in the same MGR1 format.
"""

import json
import os
import struct
import sys
import time

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_region import write_graph  # noqa: E402

MIN_NETWORK = 100


def read_mgr(path):
    b = open(path, 'rb').read()
    assert b[:4] == b'MGR1', path
    _, n, e = struct.unpack_from('<III', b, 4)
    o = 16

    def take(dt, k):
        nonlocal o
        a = np.frombuffer(b, dtype=dt, count=k, offset=o)
        o += a.nbytes
        return a

    lat, lon, first = take('<i4', n), take('<i4', n), take('<u4', n + 1)
    dst, ln, car = take('<u4', e), take('<u2', e), take('u1', e)
    src = np.repeat(np.arange(n, dtype=np.int64), np.diff(first).astype(np.int64))
    return lat, lon, src, dst.astype(np.int64), ln, car


def main():
    out, paths = sys.argv[1], sys.argv[2:]
    t0 = time.time()
    parts = [read_mgr(p) for p in paths]
    keys = np.concatenate([(la.astype(np.int64) << 32) | (lo.astype(np.int64) & 0xffffffff)
                           for la, lo, *_ in parts])
    uniq, inv = np.unique(keys, return_inverse=True)
    src, dst, ln, car = [], [], [], []
    off = 0
    for la, _, s, d, l, c in parts:
        m = inv[off:off + len(la)]
        off += len(la)
        ok = c > 0
        src.append(m[s[ok]])
        dst.append(m[d[ok]])
        ln.append(l[ok])
        car.append(c[ok])
    src, dst, ln, car = (np.concatenate(x) for x in (src, dst, ln, car))
    n = len(uniq)
    print(f'{len(paths)} files: {len(keys)} nodes, {n} unique; {len(src)} edges')

    # Drop duplicate edges (the same way from two states' files).
    order = np.lexsort((car, ln, dst, src))
    src, dst, ln, car = (x[order] for x in (src, dst, ln, car))
    dup = np.r_[False, (src[1:] == src[:-1]) & (dst[1:] == dst[:-1])
                & (ln[1:] == ln[:-1]) & (car[1:] == car[:-1])]
    src, dst, ln, car = (x[~dup] for x in (src, dst, ln, car))
    print(f'dropped {int(dup.sum())} duplicate edges')

    # Keep every strongly connected network of at least MIN_NETWORK nodes,
    # not only the largest: Alaska, Hawaii (each island) and ferry-only
    # places have highway networks of their own.
    m = coo_matrix((np.ones(len(src), dtype=np.int8), (src, dst)), shape=(n, n)).tocsr()
    _, labels = connected_components(m, directed=True, connection='strong')
    sizes = np.bincount(labels)
    big = sizes >= MIN_NETWORK
    ok = big[labels[src]] & big[labels[dst]] & (labels[src] == labels[dst])
    print(f'kept {int(big.sum())} networks of {MIN_NETWORK}+ nodes; '
          f'dropped {int((~ok).sum())} edges in smaller ones')
    src, dst, ln, car = src[ok], dst[ok], ln[ok], car[ok]

    used = np.zeros(n, dtype=bool)
    used[src] = used[dst] = True
    remap = np.cumsum(used) - 1
    src, dst = remap[src], remap[dst]
    uniq = uniq[used]
    n = len(uniq)

    order = np.argsort(src, kind='stable')
    src, dst, ln, car = (x[order] for x in (src, dst, ln, car))
    first = np.zeros(n + 1, dtype=np.uint32)
    np.cumsum(np.bincount(src, minlength=n), out=first[1:])
    zeros = np.zeros(len(dst), dtype=np.uint8)
    g = {
        'lat': (uniq >> 32).astype(np.int32),
        'lon': (uniq & 0xffffffff).astype(np.uint32).view(np.int32),
        'first': first, 'dst': dst.astype(np.uint32), 'len': ln.astype(np.uint16),
        'car': car.astype(np.uint8), 'bike': zeros, 'foot': zeros,
    }
    n, e = write_graph(g, out)
    report = {'files': len(paths), 'nodes': n, 'directed_edges': e,
              'graph_bytes': os.path.getsize(out), 'seconds': round(time.time() - t0)}
    with open(os.path.splitext(out)[0] + '-report.json', 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2)
    print(json.dumps(report))


if __name__ == '__main__':
    main()
