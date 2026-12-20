"""Tests for prune_releases.plan (T21). Run: python -m unittest tools/test_prune_releases.py"""

import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from prune_releases import plan  # noqa: E402

NOW = dt.datetime(2027, 2, 3, 8, 0, tzinfo=dt.timezone.utc)


def rel(tag, day, pre=False, latest=False, draft=False):
    return {"tagName": tag, "createdAt": f"{day}T07:00:00Z",
            "isPrerelease": pre, "isLatest": latest, "isDraft": draft}


class PlanTest(unittest.TestCase):
    def test_keeps_newest_two_full_and_recent_prereleases(self):
        rs = [rel("data-2027-02-03-r30", "2027-02-03", latest=True),
              rel("data-2027-01-03-r20", "2027-01-03"),
              rel("data-2026-12-19-r7", "2026-12-19"),
              rel("data-2026-12-20-r12", "2026-12-20", pre=True),
              rel("data-2027-01-25-r25", "2027-01-25", pre=True)]
        doomed, reason = plan(rs, NOW, "data-2027-02-03-r30")
        self.assertIsNone(reason)
        self.assertEqual(doomed, ["data-2026-12-19-r7", "data-2026-12-20-r12"])

    def test_fewer_than_two_full_deletes_nothing(self):
        rs = [rel("data-2026-12-19-r7", "2026-12-19", latest=True),
              rel("data-2026-11-01-r1", "2026-11-01", pre=True)]
        doomed, reason = plan(rs, NOW)
        self.assertEqual(doomed, [])
        self.assertIn("only 1", reason)

    def test_new_release_not_latest_deletes_nothing(self):
        rs = [rel("data-2027-02-03-r30", "2027-02-03"),
              rel("data-2027-01-03-r20", "2027-01-03", latest=True),
              rel("data-2026-12-19-r7", "2026-12-19")]
        doomed, reason = plan(rs, NOW, "data-2027-02-03-r30")
        self.assertEqual(doomed, [])
        self.assertIn("not the latest", reason)

    def test_latest_older_than_newest_two_deletes_nothing(self):
        rs = [rel("data-2027-02-03-r30", "2027-02-03"),
              rel("data-2027-01-03-r20", "2027-01-03"),
              rel("data-2026-12-19-r7", "2026-12-19", latest=True)]
        doomed, reason = plan(rs, NOW)
        self.assertEqual(doomed, [])
        self.assertIn("not among", reason)

    def test_never_deletes_keep_tag_drafts_or_foreign_tags(self):
        rs = [rel("data-2027-02-03-r30", "2027-02-03", latest=True),
              rel("data-2027-01-03-r20", "2027-01-03"),
              rel("v1.0", "2026-01-01"),
              rel("data-2026-10-01-r0", "2026-10-01", draft=True),
              rel("data-2027-01-01-r19", "2027-01-01", pre=True)]
        doomed, _ = plan(rs, NOW, "data-2027-02-03-r30")
        self.assertEqual(doomed, ["data-2027-01-01-r19"])

    def test_prerelease_exactly_fourteen_days_is_kept(self):
        rs = [rel("data-2027-02-03-r30", "2027-02-03", latest=True),
              rel("data-2027-01-03-r20", "2027-01-03"),
              {"tagName": "data-2027-01-20-r24", "createdAt": "2027-01-20T08:00:00Z",
               "isPrerelease": True, "isLatest": False}]
        doomed, _ = plan(rs, NOW)
        self.assertEqual(doomed, [])


if __name__ == "__main__":
    unittest.main()
