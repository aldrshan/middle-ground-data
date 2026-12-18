"""Writes manifest.json for a release, from the built files in a folder.

  python tools/manifest.py dist <release tag>

The folder holds <state>-graph.mgr, <state>-places.jsonl.gz and
<state>-report.json for each state, and us-highways.mgr, the national
highway map (T1e; listed under "highways", which format 1 readers ignore).
The app reads the manifest from
https://github.com/aldrshan/middle-ground-data/releases/latest/download/manifest.json
then downloads each file from the tagged release and checks its size and
SHA-256.
"""

import hashlib
import json
import os
import sys
from datetime import datetime, timezone

FORMAT = 1  # bump when the manifest's shape changes


def describe(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return {'name': os.path.basename(path), 'bytes': os.path.getsize(path), 'sha256': h.hexdigest()}


def main():
    folder, tag = sys.argv[1], sys.argv[2]
    states = {}
    for name in sorted(os.listdir(folder)):
        if not name.endswith('-report.json'):
            continue
        state = name[:-len('-report.json')]
        with open(os.path.join(folder, name), encoding='utf-8') as f:
            report = json.load(f)
        states[state] = {
            'bbox': report['bbox'],
            'graph': describe(os.path.join(folder, f'{state}-graph.mgr')),
            'places': describe(os.path.join(folder, f'{state}-places.jsonl.gz')),
            'nodes': report['nodes'],
            'places_count': report['places'],
        }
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
    with open(os.path.join(folder, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=1, ensure_ascii=False)
    print(f'manifest: {len(states)} states')


if __name__ == '__main__':
    main()
