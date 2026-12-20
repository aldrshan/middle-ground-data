"""Delete old data releases (T21): don't be a data hog.

Keeps the newest two full releases (the new one, plus the one before it as
a spare if the new one turns out bad) and deletes older ones with their
tags. Deletes test pre-releases older than 14 days. Phones download only
from releases/latest, and a state already on a phone doesn't need its
release, so nothing on a phone depends on an old release.

Guards: deletes nothing if fewer than two full releases exist, or if
--keep-tag (the release this run just made) isn't the latest. Never
deletes --keep-tag, drafts, or a release whose tag doesn't start "data-".

Run after `gh release create` in the publish job:
    python3 tools/prune_releases.py --keep-tag "$tag"
Dry run against the real list (prints, deletes nothing):
    python tools/prune_releases.py --dry-run
Needs the gh CLI, logged in (GH_TOKEN in Actions).
"""

import argparse
import datetime as dt
import json
import subprocess
import sys

REPO = "aldrshan/middle-ground-data"
KEEP_FULL = 2
PRERELEASE_DAYS = 14


def _time(r):
    return dt.datetime.fromisoformat(r["createdAt"].replace("Z", "+00:00"))


def plan(releases, now, keep_tag=None):
    """Returns (tags to delete, reason if nothing may be deleted)."""
    ours = [r for r in releases
            if r["tagName"].startswith("data-") and not r.get("isDraft")]
    full = sorted((r for r in ours if not r["isPrerelease"]),
                  key=_time, reverse=True)
    if len(full) < KEEP_FULL:
        return [], f"only {len(full)} full release(s); keeping everything"
    latest = [r["tagName"] for r in ours if r.get("isLatest")]
    if keep_tag is not None and latest != [keep_tag]:
        return [], f"{keep_tag} is not the latest release ({latest}); keeping everything"
    kept = {r["tagName"] for r in full[:KEEP_FULL]}
    if latest and latest[0] not in kept:
        return [], f"latest {latest[0]} is not among the newest {KEEP_FULL}; keeping everything"
    doomed = [r["tagName"] for r in full[KEEP_FULL:]]
    cutoff = now - dt.timedelta(days=PRERELEASE_DAYS)
    doomed += [r["tagName"] for r in ours
               if r["isPrerelease"] and _time(r) < cutoff]
    return [t for t in doomed if t != keep_tag], None


def _gh(*args):
    return subprocess.run(["gh", *args, "-R", REPO], check=True,
                          capture_output=True, text=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--keep-tag", help="the release this run just made")
    ap.add_argument("--dry-run", action="store_true",
                    help="print what would be deleted, delete nothing")
    args = ap.parse_args()

    releases = json.loads(_gh(
        "release", "list", "--limit", "200", "--json",
        "tagName,isLatest,isPrerelease,isDraft,createdAt"))
    for r in sorted(releases, key=_time, reverse=True):
        kind = "pre-release" if r["isPrerelease"] else "full"
        mark = " (latest)" if r.get("isLatest") else ""
        print(f"  found {r['tagName']}  {kind}{mark}  {r['createdAt']}")

    doomed, reason = plan(releases, dt.datetime.now(dt.timezone.utc),
                          args.keep_tag)
    if reason:
        print(f"Nothing deleted: {reason}.")
        return
    if not doomed:
        print("Nothing to delete.")
    for tag in doomed:
        if args.dry_run:
            print(f"Would delete {tag}")
        else:
            print(f"Deleting {tag}")
            _gh("release", "delete", tag, "--yes", "--cleanup-tag")


if __name__ == "__main__":
    sys.exit(main())
