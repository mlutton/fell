"""Feed freshness and two writers to Kept, by value."""

import json
import unittest
from pathlib import Path

from fell.core.picture import current_picture
from fell.core.screens import time_text
from fell.shell.app import Kept

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
COST = "work-status-cost"
WORK = "work-status-both"
PLAN = "plan-view"
AT = 1930478400  # Whole seconds since 1970.


def read(feed, at=AT):
    if feed == COST:
        value = {"version": 1, "repo": "sample-org/sample-home", "read_at": time_text(at), "days": 7,
                 "not_read": [], "cost": [], "reads": {"files": 0, "opened": 0, "cache": "off"}}
    else:
        value = json.loads((SAMPLE / (feed + ".json")).read_text(encoding="utf-8"))
    return feed, time_text(at), 0, value


class CostFeed(unittest.TestCase):
    def test_freshness_at_each_feeds_boundary(self):
        for feed, limit_seconds in ((WORK, 540), (PLAN, 540), (COST, 5400)):
            for extra_seconds, expected in ((0, "fresh"), (1, "stale")):
                with self.subTest(feed=feed, extra_seconds=extra_seconds):
                    row = current_picture([read(feed)], AT + limit_seconds + extra_seconds, (feed,))[feed]
                    self.assertEqual(row["state"], expected)

    def test_cost_failure_or_absence_leaves_other_rows_alone(self):
        regular = [read(WORK), read(PLAN)]
        expected = current_picture(regular, AT, (WORK, PLAN))
        for cost_reads, state in (([], "none"), ([read(COST)], "fresh"), ([(COST, time_text(AT), 1, None)], "failed")):
            with self.subTest(state=state):
                picture = current_picture(regular + cost_reads, AT, (WORK, PLAN, COST))
                self.assertEqual({WORK: picture[WORK], PLAN: picture[PLAN]}, expected)
                self.assertEqual(picture[COST]["state"], state)

    def test_each_writer_merges_at_the_time_it_keeps_the_result(self):
        regular = [read(WORK, AT + 1), read(PLAN, AT + 1)]
        cost = [read(COST, AT + 2)]
        checkout = ("abc1234", 0)
        for order in ((regular, cost), (cost, regular)):
            with self.subTest(first=order[0][0][0]):
                kept = Kept([read(WORK), read(PLAN), read(COST)])
                self.assertTrue(hasattr(kept, "merge"))
                for reads in order:
                    kept.merge(reads, lambda: AT + 3, checkout=checkout if reads is regular else None)
                reads, line = kept.snapshot()
                self.assertCountEqual(reads, regular + cost)
                self.assertEqual(line, checkout)
                picture = current_picture(reads, AT + 3, (WORK, PLAN, COST))
                self.assertEqual([row["good_age"] for row in picture.values()], [2, 2, 1])
