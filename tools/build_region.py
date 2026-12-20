"""Build a Middle Ground region bundle from an OpenStreetMap .pbf extract.

Outputs (T0 spike, candidate "Dart graph"):
  <out>/graph.mgr        compact road graph read by GraphTravelTimeService
  <out>/places.jsonl.gz  named places for the category tags
  <out>/report.json      sizes, counts and tag check for the spike note

Usage:
  python tools/build_region.py georgia-latest.osm.pbf out/georgia [georgia.poly] [--highways]

--highways (T1d spike) builds only the major roads (motorway, trunk, primary
and their links), for cars, with no places: one piece of the national
highway graph, which tools/join_highways.py joins into one file. Its nodes
are highway junctions, way ends and points every HIGHWAY_EDGE_M; junctions
and way ends are also nodes of the full state graph, so the app joins the
two on shared coordinates like neighboring states.

The optional .poly is Geofabrik's outline for the extract. With it, island
pruning keeps the one-way stubs that cross the state line, so the app can
join neighboring states (T1c in the app repo).

Needs: pip install -r tools/requirements.txt
Run monthly for every state by .github/workflows/build.yml.

Graph file format (little endian), version 1:
  char[4]  magic "MGR1"
  u32      version (1)
  u32      node count N
  u32      directed edge count E
  i32[N]   latitude  * 1e6
  i32[N]   longitude * 1e6
  u32[N+1] first edge of each node (CSR offsets)
  u32[E]   edge target node
  u16[E]   edge length in decimeters
  u8[E]    car speed km/h  (0 = not allowed in this direction)
  u8[E]    bike speed km/h (0 = not allowed)
  u8[E]    foot speed km/h (0 = not allowed)

Nodes are intersections plus points inserted so no edge is longer than
MAX_EDGE_M, which keeps snapping a point to the nearest node accurate.
Turn restrictions, maxspeed tags and elevation are ignored: good enough
to compare two people's travel times, not for navigation.
"""

import gzip
import json
import math
import os
import struct
import sys
import time
from array import array

import numpy as np
import osmium

MAX_EDGE_M = 200.0
HIGHWAY_EDGE_M = 6000.0
# Edge lengths are u16 decimeters: an edge is cut before it passes this.
EDGE_LIMIT_M = 6500.0

HIGHWAYS = {'motorway', 'motorway_link', 'trunk', 'trunk_link', 'primary', 'primary_link'}

# km/h by highway type. Missing = not allowed for that mode.
CAR = {
    'motorway': 105, 'motorway_link': 60, 'trunk': 90, 'trunk_link': 50,
    'primary': 75, 'primary_link': 45, 'secondary': 65, 'secondary_link': 40,
    'tertiary': 55, 'tertiary_link': 35, 'unclassified': 45, 'residential': 35,
    'living_street': 15, 'service': 20, 'road': 35,
}
BIKE = {
    'trunk': 16, 'trunk_link': 16, 'primary': 16, 'primary_link': 16,
    'secondary': 16, 'secondary_link': 16, 'tertiary': 16, 'tertiary_link': 16,
    'unclassified': 16, 'residential': 16, 'living_street': 12, 'service': 14,
    'road': 15, 'cycleway': 18, 'path': 12, 'track': 12, 'bridleway': 8,
}
FOOT = {k: 5 for k in [
    'trunk', 'trunk_link', 'primary', 'primary_link', 'secondary', 'secondary_link',
    'tertiary', 'tertiary_link', 'unclassified', 'residential', 'living_street',
    'service', 'road', 'cycleway', 'path', 'track', 'footway', 'pedestrian',
    'steps', 'bridleway',
]}
FOOT['steps'] = 2

NO = {'no', 'private'}

# Must match lib/core/category.dart, including the fallback tags.
PLACE_TAGS = {
    ('amenity', 'restaurant'), ('amenity', 'fast_food'), ('amenity', 'food_court'),
    ('amenity', 'fuel'), ('shop', 'convenience'),
    ('amenity', 'police'), ('amenity', 'fire_station'),
    ('leisure', 'park'),
    ('amenity', 'cafe'),
    ('amenity', 'pharmacy'), ('healthcare', 'pharmacy'), ('shop', 'chemist'),
    ('amenity', 'hospital'), ('amenity', 'clinic'), ('healthcare', 'clinic'),
    ('amenity', 'doctors'),
    # Attractions (T19): sightseeing only, no monuments or memorials (often
    # roadside plaques), no entertainment venues.
    ('tourism', 'attraction'), ('tourism', 'museum'), ('tourism', 'gallery'),
    ('tourism', 'zoo'), ('tourism', 'aquarium'), ('tourism', 'theme_park'),
    ('tourism', 'viewpoint'), ('leisure', 'water_park'),
    ('historic', 'fort'), ('historic', 'battlefield'), ('historic', 'castle'),
    # Hotels (T20): places to get a room for the night. No campsites, cabins
    # or short-term rentals.
    ('tourism', 'hotel'), ('tourism', 'motel'), ('tourism', 'guest_house'),
    ('tourism', 'hostel'),
}


def way_speeds(tags, highways_only=False):
    """Returns (car_fwd, car_bwd, bike_fwd, bike_bwd, foot) km/h, or None."""
    hw = tags.get('highway')
    if hw is None or tags.get('area') == 'yes':
        return None
    if highways_only:
        if hw not in HIGHWAYS:
            return None
        sp = way_speeds(tags)
        if sp is None or sp[0] == sp[1] == 0:
            return None
        return sp[0], sp[1], 0, 0, 0
    access = tags.get('access')
    car = CAR.get(hw, 0)
    bike = BIKE.get(hw, 0)
    foot = FOOT.get(hw, 0)
    if access in NO:
        car = bike = foot = 0
    if tags.get('motor_vehicle') in NO or tags.get('motorcar') in NO:
        car = 0
    if tags.get('bicycle') in NO:
        bike = 0
    elif tags.get('bicycle') in ('yes', 'designated') and bike == 0 and hw in ('footway', 'pedestrian'):
        bike = 10
    if tags.get('foot') in NO:
        foot = 0
    elif tags.get('foot') in ('yes', 'designated') and foot == 0:
        foot = 5
    if car == bike == foot == 0:
        return None

    oneway = tags.get('oneway')
    implied = hw in ('motorway', 'motorway_link') or tags.get('junction') == 'roundabout'
    car_f = car_b = car
    bike_f = bike_b = bike
    if oneway in ('yes', 'true', '1') or (implied and oneway != 'no'):
        car_b = 0
        if tags.get('oneway:bicycle') != 'no':
            bike_b = 0
    elif oneway == '-1':
        car_f = 0
        if tags.get('oneway:bicycle') != 'no':
            bike_f = 0
    return car_f, car_b, bike_f, bike_b, foot


def address(tags):
    street = ' '.join(x for x in (tags.get('addr:housenumber'), tags.get('addr:street')) if x)
    parts = [p for p in (street, tags.get('addr:city'), tags.get('addr:state')) if p]
    return ', '.join(parts)


class Collector(osmium.SimpleHandler):
    def __init__(self, highways_only=False):
        super().__init__()
        self.highways_only = highways_only
        self.ref_ids = array('q')
        self.ref_lat = array('i')
        self.ref_lon = array('i')
        self.way_start = array('q', [0])
        self.way_speed = array('B')  # 5 bytes per way
        self.places = []

    def _place(self, tags, lat, lon, osm_id):
        name = tags.get('name')
        if not name:
            return
        hits = [f'{k}={v}' for k, v in PLACE_TAGS if tags.get(k) == v]
        if hits:
            self.places.append({'id': osm_id, 'name': name, 'address': address(tags),
                                'lat': round(lat, 6), 'lon': round(lon, 6), 'tags': hits})

    def node(self, n):
        if len(n.tags) > 1 and not self.highways_only:
            self._place(n.tags, n.location.lat, n.location.lon, f'n{n.id}')

    def way(self, w):
        tags = w.tags
        sp = way_speeds(tags, self.highways_only)
        if sp is None:
            if self.highways_only:
                return
            if len(tags) > 1 and w.is_closed() and len(w.nodes) > 2:
                try:
                    lats = [n.location.lat for n in w.nodes]
                    lons = [n.location.lon for n in w.nodes]
                except osmium.InvalidLocationError:
                    return
                self._place(tags, sum(lats) / len(lats), sum(lons) / len(lons), f'w{w.id}')
            return
        try:
            for n in w.nodes:
                self.ref_ids.append(n.ref)
                self.ref_lat.append(round(n.location.lat * 1e6))
                self.ref_lon.append(round(n.location.lon * 1e6))
        except osmium.InvalidLocationError:
            # Way crosses the extract boundary: drop the refs already added.
            del self.ref_ids[self.way_start[-1]:]
            del self.ref_lat[self.way_start[-1]:]
            del self.ref_lon[self.way_start[-1]:]
            return
        self.way_start.append(len(self.ref_ids))
        self.way_speed.extend(sp)


def build_graph(c, outside=None, max_edge_m=MAX_EDGE_M):
    ids = np.frombuffer(c.ref_ids, dtype=np.int64)
    uniq, counts = np.unique(ids, return_counts=True)
    shared = counts[np.searchsorted(uniq, ids)] > 1
    del uniq, counts

    lat = c.ref_lat
    lon = c.ref_lon
    starts = c.way_start
    speeds = c.way_speed
    index = {}  # osm id of key node -> graph index
    n_lat = array('i')
    n_lon = array('i')
    e_src, e_dst, e_len = array('I'), array('I'), array('I')
    e_spd = array('B')

    def key(i):
        oid = c.ref_ids[i]
        g = index.get(oid)
        if g is None:
            g = len(n_lat)
            index[oid] = g
            n_lat.append(lat[i])
            n_lon.append(lon[i])
        return g

    kx_cache = {}
    for w in range(len(starts) - 1):
        a, b = starts[w], starts[w + 1]
        if b - a < 2:
            continue
        sp = speeds[w * 5:w * 5 + 5]
        src = key(a)
        acc = 0.0
        for i in range(a + 1, b):
            la0, la1 = lat[i - 1], lat[i]
            band = la1 // 100000
            kx = kx_cache.get(band)
            if kx is None:
                kx = kx_cache[band] = math.cos(math.radians(la1 / 1e6))
            dy = (la1 - la0) * 0.1111949  # 1e-6 deg lat in meters
            dx = (lon[i] - lon[i - 1]) * 0.1111949 * kx
            seg = math.sqrt(dx * dx + dy * dy)
            if acc > 0 and acc + seg > EDGE_LIMIT_M:
                # Cut at the previous point so the length fits in u16 dm.
                dst = key(i - 1)
                e_src.append(src)
                e_dst.append(dst)
                e_len.append(min(65535, max(1, round(acc * 10))))
                e_spd.extend(sp)
                src, acc = dst, 0.0
            acc += seg
            if shared[i] or i == b - 1 or acc >= max_edge_m:
                dst = key(i)
                if dst != src:
                    e_src.append(src)
                    e_dst.append(dst)
                    e_len.append(min(65535, max(1, round(acc * 10))))
                    e_spd.extend(sp)
                src, acc = dst, 0.0

    n = len(n_lat)
    src = np.frombuffer(e_src, dtype=np.uint32)
    dst = np.frombuffer(e_dst, dtype=np.uint32)
    ln = np.frombuffer(e_len, dtype=np.uint32).astype(np.uint16)
    sp = np.frombuffer(e_spd, dtype=np.uint8).reshape(-1, 5)

    # Forward and backward directed edges; drop directions nobody may use.
    d_src = np.concatenate([src, dst])
    d_dst = np.concatenate([dst, src])
    d_len = np.concatenate([ln, ln])
    d_car = np.concatenate([sp[:, 0], sp[:, 1]])
    d_bike = np.concatenate([sp[:, 2], sp[:, 3]])
    d_foot = np.concatenate([sp[:, 4], sp[:, 4]])
    keep = (d_car > 0) | (d_bike > 0) | (d_foot > 0)
    d_src, d_dst, d_len, d_car, d_bike, d_foot = (
        x[keep] for x in (d_src, d_dst, d_len, d_car, d_bike, d_foot))

    lat_deg = np.frombuffer(n_lat, dtype=np.int32) / 1e6
    lon_deg = np.frombuffer(n_lon, dtype=np.int32) / 1e6
    node_outside = None
    if outside is not None:
        node_outside = lambda ids: outside(lon_deg[ids], lat_deg[ids])  # noqa: E731
    prune_islands(n, d_src, d_dst, d_car, d_bike, d_foot, outside=node_outside,
                  lonlat=(lon_deg, lat_deg))

    order = np.argsort(d_src, kind='stable')
    d_src, d_dst, d_len, d_car, d_bike, d_foot = (
        x[order] for x in (d_src, d_dst, d_len, d_car, d_bike, d_foot))
    first = np.zeros(n + 1, dtype=np.uint32)
    np.cumsum(np.bincount(d_src, minlength=n), out=first[1:])
    return {
        'lat': np.frombuffer(n_lat, dtype=np.int32), 'lon': np.frombuffer(n_lon, dtype=np.int32),
        'first': first, 'dst': d_dst.astype(np.uint32), 'len': d_len,
        'car': d_car, 'bike': d_bike, 'foot': d_foot,
    }


PRUNED = {}
KEPT_AT_BORDER = {}
NETWORKS_KEPT = {}

# Island pruning keeps the largest strongly connected network and every other
# one that looks like an island (T1g): Hawaii's islands and ferry-only islands
# such as Sapelo have road networks of their own. An island has at least
# MIN_ISLAND nodes and lies at least ISLAND_GAP_M from every network already
# kept, which water gives it. Gated bases and estates, private drives and
# mapped parking lots sit within metres of the public roads at their gates, so
# they are still closed: a point snapped onto one could reach nothing. Measured
# in session 18: Schofield Barracks 17 m, Robins AFB 7 m, Kaneohe Marine base
# 809 m from the main network; Lanai 80 km, Sapelo 6.4 km, Cumberland 3.3 km.
MIN_ISLAND = 100
ISLAND_GAP_M = 1000


def _reach(n, s, d, seeds):
    """Nodes reachable from any of [seeds] along edges s -> d."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import breadth_first_order

    rows = np.concatenate([s, np.full(len(seeds), n, dtype=s.dtype)])
    cols = np.concatenate([d, seeds.astype(d.dtype)])
    m = coo_matrix((np.ones(len(rows), dtype=np.int8), (rows, cols)), shape=(n + 1, n + 1)).tocsr()
    r = np.zeros(n + 1, dtype=bool)
    r[breadth_first_order(m, n, directed=True, return_predecessors=False)] = True
    return r[:n]


def _islands(sizes, labels, lon, lat, outside):
    """Which strongly connected components to keep: the largest, plus islands.

    Candidates of MIN_ISLAND+ nodes are taken largest first; one is kept when
    its nearest node is at least ISLAND_GAP_M from every node kept so far and
    most of its nodes are inside the state (scraps of a neighbor's roads that
    the extract cut off belong to the neighbor's file).
    """
    from scipy.spatial import cKDTree

    order = np.argsort(sizes)[::-1]
    big = np.zeros(len(sizes), dtype=bool)
    big[order[0]] = True
    cands = [c for c in order[1:] if sizes[c] >= MIN_ISLAND]
    if not cands or lon is None:
        return big
    # Metres on a flat projection around the state's mean latitude: plenty
    # for telling 1 km from 10 m.
    kx = 111320 * np.cos(np.radians(float(lat.mean())))
    xy = lambda ids: np.column_stack([lon[ids] * kx, lat[ids] * 110540])  # noqa: E731
    by_label = np.argsort(labels, kind='stable')
    starts = np.concatenate([[0], np.cumsum(np.bincount(labels, minlength=len(sizes)))])
    members = lambda c: by_label[starts[c]:starts[c + 1]]  # noqa: E731
    main_tree = cKDTree(xy(members(order[0])))
    others = []
    for c in cands:
        ids = members(c)
        if outside is not None and outside(ids).mean() > 0.5:
            continue
        pts = xy(ids)
        gap = main_tree.query(pts, distance_upper_bound=ISLAND_GAP_M)[0].min()
        if gap >= ISLAND_GAP_M and others:
            gap = cKDTree(np.concatenate(others)).query(pts, distance_upper_bound=ISLAND_GAP_M)[0].min()
        if gap >= ISLAND_GAP_M:
            big[c] = True
            others.append(pts)
    return big


def prune_islands(n, src, dst, *speed_arrays, outside=None, lonlat=None):
    """Closes edges outside each mode's main strongly connected components.

    The main components are the largest one and the islands `_islands` picks
    (T1g). Without this a point can snap onto an isolated scrap of road (a
    private drive, a mapped parking lot, a gated base), and every query to it
    then searches the whole region before reporting it unreachable. Edits the
    speed arrays in place. [lonlat] is (lon, lat) of every node, in degrees;
    without it only the largest component is kept.

    [outside] (node ids -> bool array) marks nodes beyond the state line. A
    one-way carriageway that crosses the line dead-ends in the extract, so it
    is not strongly connected here, but it is in the joined network. Edges on
    a path from a main component to such a node, or from one back to a main
    component, are kept.
    """
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    for name, sp in zip(('car', 'bike', 'foot'), speed_arrays):
        open_ = sp > 0
        m = coo_matrix((np.ones(int(open_.sum()), dtype=np.int8),
                        (src[open_], dst[open_])), shape=(n, n)).tocsr()
        _, labels = connected_components(m, directed=True, connection='strong')
        sizes = np.bincount(labels)
        lon, lat = lonlat if lonlat is not None else (None, None)
        big = _islands(sizes, labels, lon, lat, outside)
        in_main = big[labels]
        bad = open_ & (~in_main[src] | ~in_main[dst])
        kept = 0
        if outside is not None and bad.any():
            cand = np.unique(np.concatenate([src[bad], dst[bad]]))
            out_ids = cand[outside(cand)]
            if len(out_ids):
                s, d = src[open_], dst[open_]
                main_ids = np.nonzero(in_main)[0]
                keep = ((_reach(n, s, d, main_ids) & _reach(n, d, s, out_ids))
                        | (_reach(n, s, d, out_ids) & _reach(n, d, s, main_ids)) | in_main)
                border = bad & keep[src] & keep[dst]
                kept = int(border.sum())
                bad &= ~border
        sp[bad] = 0
        PRUNED[name] = int(bad.sum())
        KEPT_AT_BORDER[name] = kept
        NETWORKS_KEPT[name] = int(big.sum())
        print(f'{name}: kept {int(big.sum())} networks {np.sort(sizes[big])[::-1].tolist()} nodes, '
              f'closed {int(bad.sum())} island edges, kept {kept} at the state line')


def read_poly(path):
    """Geofabrik .poly -> (outer rings, holes), each ring an (k, 2) lon/lat array."""
    outer, holes, ring, hole = [], [], None, False
    with open(path, encoding='utf-8') as f:
        lines = [x.strip() for x in f if x.strip()]
    for line in lines[1:]:
        if line == 'END':
            if ring is not None:
                (holes if hole else outer).append(np.array(ring))
                ring = None
            continue
        if ring is None:
            hole, ring = line.startswith('!'), []
            continue
        ring.append([float(v) for v in line.split()[:2]])
    return outer, holes


def _in_rings(rings, x, y):
    inside = np.zeros(len(x), dtype=bool)
    for r in rings:
        xi, yi = r[:, 0], r[:, 1]
        xj, yj = np.roll(xi, 1), np.roll(yi, 1)
        hit = np.zeros(len(x), dtype=bool)
        for k in range(len(r)):
            c = (yi[k] > y) != (yj[k] > y)
            if c.any():
                xc = (xj[k] - xi[k]) * (y[c] - yi[k]) / (yj[k] - yi[k]) + xi[k]
                hit[np.nonzero(c)[0][x[c] < xc]] ^= True
        inside |= hit
    return inside


def outside_poly(path):
    """A function (lon array, lat array) -> bool array: True beyond the outline."""
    outer, holes = read_poly(path)
    return lambda x, y: ~_in_rings(outer, x, y) | _in_rings(holes, x, y)


def write_graph(g, path):
    n, e = len(g['lat']), len(g['dst'])
    with open(path, 'wb') as f:
        f.write(b'MGR1')
        f.write(struct.pack('<III', 1, n, e))
        for k in ('lat', 'lon', 'first', 'dst', 'len', 'car', 'bike', 'foot'):
            f.write(g[k].astype(g[k].dtype.newbyteorder('<')).tobytes())
    return n, e


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    highways = '--highways' in sys.argv[1:]
    pbf, out = args[0], args[1]
    poly = args[2] if len(args) > 2 else None
    os.makedirs(out, exist_ok=True)
    t0 = time.time()
    c = Collector(highways)
    c.apply_file(pbf, locations=True, idx='flex_mem')
    t1 = time.time()
    print(f'read: {len(c.way_start) - 1} routable ways, {len(c.ref_ids)} refs, '
          f'{len(c.places)} places in {t1 - t0:.0f}s')

    g = build_graph(c, outside_poly(poly) if poly else None,
                    HIGHWAY_EDGE_M if highways else MAX_EDGE_M)
    graph_path = os.path.join(out, 'graph.mgr')
    n, e = write_graph(g, graph_path)
    t2 = time.time()
    print(f'graph: {n} nodes, {e} directed edges in {t2 - t1:.0f}s')

    places_path = os.path.join(out, 'places.jsonl.gz')
    with gzip.open(places_path, 'wt', encoding='utf-8') as f:
        for p in c.places:
            f.write(json.dumps(p, ensure_ascii=False) + '\n')

    tag_counts = {}
    with_address = 0
    for p in c.places:
        with_address += bool(p['address'])
        for t in p['tags']:
            tag_counts[t] = tag_counts.get(t, 0) + 1
    samples = {}
    for p in c.places:
        for t in p['tags']:
            samples.setdefault(t, [])
            if len(samples[t]) < 3:
                samples[t].append(p['name'])

    report = {
        'pbf_bytes': os.path.getsize(pbf),
        'graph_bytes': os.path.getsize(graph_path),
        'places_bytes': os.path.getsize(places_path),
        'nodes': n, 'directed_edges': e,
        'car_edges': int((g['car'] > 0).sum()), 'bike_edges': int((g['bike'] > 0).sum()),
        'foot_edges': int((g['foot'] > 0).sum()),
        'island_edges_closed': PRUNED,
        'networks_kept': NETWORKS_KEPT,
        'border_edges_kept': KEPT_AT_BORDER if poly else None,
        # [min lon, min lat, max lon, max lat] of the graph's nodes, for
        # choosing which states cover a trip (T1c).
        'bbox': [round(int(g['lon'].min()) / 1e6, 6), round(int(g['lat'].min()) / 1e6, 6),
                 round(int(g['lon'].max()) / 1e6, 6), round(int(g['lat'].max()) / 1e6, 6)],
        'places': len(c.places), 'places_with_address': with_address,
        'tag_counts': dict(sorted(tag_counts.items())), 'samples': samples,
        'highways_only': highways,
        'build_seconds': round(time.time() - t0),
    }
    with open(os.path.join(out, 'report.json'), 'w', encoding='utf-8') as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    print(json.dumps({k: v for k, v in report.items() if k != 'samples'}, indent=2))


if __name__ == '__main__':
    main()
