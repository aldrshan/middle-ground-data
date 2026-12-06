"""Reference graph from several extracts read into one Collector (crossing
ways appear twice; harmless for shortest paths). usage: refbuild.py out.mgr a.pbf b.pbf ..."""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_region as br
c = br.Collector()
for p in sys.argv[2:]:
    c.apply_file(p, locations=True, idx='flex_mem')
    print('read', p, len(c.ref_ids), flush=True)
g = br.build_graph(c)
print(br.write_graph(g, sys.argv[1]))
