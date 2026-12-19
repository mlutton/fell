"""Tests of `fell.core.picture`: the current picture of each read, by value on literals.

Each test of a row asserts all six keys of it (`problem` is checked by prefix in one case), and `good` and `attempt` as the tuples given. The valid
values of the three feeds are the sample files, copied before any change.
"""

import copy
import json
import unittest
from pathlib import Path

from fell.core.picture import NOT_JSON, POLL_SECONDS, STALE_SECONDS, current_picture
from fell.core.shapes import parse_time

SAMPLE = Path(__file__).resolve().parents[2] / "sample"

FEED = "work-status-both"
SPEND = "work-status-spend"
PLAN = "plan-view"
READS = "reads"
FEEDS = (FEED, SPEND, PLAN)

AT = "2031-03-05T12:00:00Z"
EARLIER = "2031-03-05T11:00:00Z"
LATER = "2031-03-06T12:00:00Z"
NOW = parse_time(AT)

# A stand-in for a row key whose value the test checks another way.
ANY = object()


class Picture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.values = {
            FEED: json.loads((SAMPLE / "work-status-both.json").read_text()),
            SPEND: json.loads((SAMPLE / "work-status-spend.json").read_text()),
            PLAN: json.loads((SAMPLE / "plan-view.json").read_text()),
        }

    def setUp(self):
        # A fresh copy per test: a test may change its value without touching the class copy.
        self.values = {feed: copy.deepcopy(value) for feed, value in self.values.items()}

    def read(self, feed, at, exit_code, value):
        return (feed, at, exit_code, value)

    def good_read(self, feed, at, exit_code=0, not_read=("a/b",)):
        """A read of the feed with the sample's value (a copy), `not_read` replaced by a list copy."""
        value = copy.deepcopy(self.values[feed])
        value["not_read"] = list(not_read)
        return (feed, at, exit_code, value)

    def assert_row(self, row, state, good, attempt, good_age, not_read, problem):
        self.assertEqual(sorted(row), ["attempt", "good", "good_age", "not_read", "problem", "state"])
        self.assertEqual(row["state"], state)
        self.assertEqual(row["good"], good)
        self.assertEqual(row["attempt"], attempt)
        self.assertEqual(row["good_age"], good_age)
        self.assertEqual(row["not_read"], not_read)
        if problem is not ANY:
            self.assertEqual(row["problem"], problem)

    def row_for(self, reads, feed, now=NOW):
        return current_picture(reads, now, (feed,))[feed]


class TheConstants(Picture):
    def test_poll_seconds_is_180_and_stale_seconds_is_three_polls(self):
        self.assertEqual(POLL_SECONDS, 180)
        self.assertEqual(STALE_SECONDS, 540)
        self.assertEqual(STALE_SECONDS, 3 * POLL_SECONDS)

    def test_not_json_is_not_none_and_not_parsed_json(self):
        self.assertIsNot(NOT_JSON, None)
        for parsed in ([], {}, "", 0, False, None):
            self.assertNotEqual(NOT_JSON, parsed)


class NoReadsAndOrder(Picture):
    def test_a_feed_with_no_read_is_none_and_the_result_follows_feeds_in_order(self):
        spend_read = self.good_read(SPEND, AT)
        picture = current_picture([spend_read], NOW, FEEDS)
        self.assertEqual(list(picture), list(FEEDS))
        self.assert_row(picture[FEED], "none", None, None, None, [], None)
        self.assert_row(picture[SPEND], "fresh", spend_read, spend_read, 0, ["a/b"], None)
        self.assert_row(picture[PLAN], "none", None, None, None, [], None)

    def test_a_read_of_a_feed_not_in_feeds_is_ignored(self):
        reads = [self.read("some-other-feed", AT, 0, {}), self.good_read(SPEND, AT)]
        picture = current_picture(reads, NOW, (SPEND,))
        self.assertEqual(list(picture), [SPEND])
        self.assert_row(picture[SPEND], "fresh", reads[1], reads[1], 0, ["a/b"], None)


class FreshAndStale(Picture):
    def test_exactly_stale_seconds_old_is_fresh_and_one_second_older_is_stale(self):
        read = self.good_read(FEED, AT)
        at_now = parse_time(AT) + STALE_SECONDS
        self.assert_row(
            self.row_for([read], FEED, at_now), "fresh", read, read, STALE_SECONDS, ["a/b"], None
        )
        one_more = at_now + 1
        self.assert_row(
            self.row_for([read], FEED, one_more), "stale", read, read, STALE_SECONDS + 1, ["a/b"], None
        )

    def test_a_read_at_now_has_age_zero_and_is_fresh(self):
        read = self.good_read(FEED, AT)
        self.assert_row(self.row_for([read], FEED), "fresh", read, read, 0, ["a/b"], None)


class TheNewestReadWins(Picture):
    def test_the_newest_attempt_wins_whatever_the_list_order(self):
        older = self.good_read(FEED, EARLIER)
        newest = self.read(FEED, AT, 1, None)
        for reads in ([older, newest], [newest, older]):
            with self.subTest(reads=[read[1] for read in reads]):
                self.assert_row(
                    self.row_for(reads, FEED),
                    "failed", older, newest,
                    parse_time(AT) - parse_time(EARLIER), ["a/b"], "exit 1",
                )

    def test_two_reads_at_the_same_at_the_one_later_in_the_list_wins(self):
        first = self.read(FEED, AT, 1, None)
        second = self.read(FEED, AT, 2, None)
        self.assert_row(self.row_for([first, second], FEED), "failed", None, second, None, [], "exit 2")
        self.assert_row(self.row_for([second, first], FEED), "failed", None, first, None, [], "exit 1")

    def test_two_good_reads_at_the_same_at_the_one_later_in_the_list_is_good(self):
        first = self.good_read(FEED, AT, not_read=("x",))
        second = self.good_read(FEED, AT, not_read=("y",))
        self.assert_row(self.row_for([first, second], FEED), "fresh", second, second, 0, ["y"], None)
        self.assert_row(self.row_for([second, first], FEED), "fresh", first, first, 0, ["x"], None)


class WhichReadsCount(Picture):
    def test_a_read_whose_at_is_not_a_time_is_left_out(self):
        bad = self.read(FEED, "yesterday", 0, copy.deepcopy(self.values[FEED]))
        self.assert_row(self.row_for([bad], FEED), "none", None, None, None, [], None)
        good = self.good_read(FEED, AT)
        self.assert_row(self.row_for([good, bad], FEED), "fresh", good, good, 0, ["a/b"], None)

    def test_good_is_the_newest_usable_read_not_the_newest_read_of_any_kind(self):
        good = self.good_read(FEED, EARLIER)
        newer_bad = self.read(FEED, AT, 0, NOT_JSON)
        even_newer = self.read(FEED, "2031-03-05T11:30:00Z", 0, None)
        row = self.row_for([good, newer_bad, even_newer], FEED)
        self.assert_row(row, "failed", good, newer_bad, parse_time(AT) - parse_time(EARLIER), ["a/b"], "not JSON")


class UsableReads(Picture):
    def test_exit_3_with_a_non_empty_not_read_is_fresh_and_carries_it(self):
        read = self.good_read(FEED, AT, exit_code=3, not_read=("a/b", "c/d"))
        self.assert_row(self.row_for([read], FEED), "fresh", read, read, 0, ["a/b", "c/d"], None)

    def test_exit_3_is_not_tied_to_a_non_empty_not_read(self):
        read = self.good_read(FEED, AT, exit_code=3, not_read=())
        self.assert_row(self.row_for([read], FEED), "fresh", read, read, 0, [], None)

    def test_exit_2_with_no_good_read_fails_and_has_no_good(self):
        read = self.read(FEED, AT, 2, None)
        self.assert_row(self.row_for([read], FEED), "failed", None, read, None, [], "exit 2")

    def test_a_value_missing_a_required_key_fails_with_that_key_first_and_keeps_an_older_good(self):
        good = self.good_read(FEED, EARLIER)
        value = copy.deepcopy(self.values[FEED])
        del value["repo"]
        bad = self.read(FEED, AT, 0, value)
        row = self.row_for([good, bad], FEED)
        self.assert_row(
            row, "failed", good, bad,
            parse_time(AT) - parse_time(EARLIER), ["a/b"], ANY,
        )
        self.assertTrue(row["problem"].startswith("repo"), row["problem"])

    def test_exit_0_with_not_json_or_none_fails(self):
        not_json = self.read(FEED, AT, 0, NOT_JSON)
        self.assert_row(self.row_for([not_json], FEED), "failed", None, not_json, None, [], "not JSON")
        no_output = self.read(FEED, AT, 0, None)
        self.assert_row(self.row_for([no_output], FEED), "failed", None, no_output, None, [], "no output")

    def test_the_exit_comes_before_the_value_in_the_problem(self):
        read = self.read(FEED, AT, 1, NOT_JSON)
        self.assert_row(self.row_for([read], FEED), "failed", None, read, None, [], "exit 1")

    def test_a_read_dated_after_now_is_never_good_and_fails_dated_after_now(self):
        future = self.read(FEED, LATER, 0, copy.deepcopy(self.values[FEED]))
        self.assert_row(self.row_for([future], FEED), "failed", None, future, None, [], "dated after now")
        good = self.good_read(FEED, EARLIER)
        row = self.row_for([good, future], FEED)
        self.assert_row(
            row, "failed", good, future,
            parse_time(AT) - parse_time(EARLIER), ["a/b"], "dated after now",
        )


class FeedsOutsideSampleKinds(Picture):
    def test_an_unknown_feed_name_never_has_a_usable_read(self):
        name = "mystery-feed"
        self.assert_row(self.row_for([], name), "none", None, None, None, [], None)
        bad_exit = self.read(name, AT, 1, None)
        self.assert_row(self.row_for([bad_exit], name), "failed", None, bad_exit, None, [], "exit 1")
        empty_object = self.read(name, AT, 0, {})
        self.assert_row(self.row_for([empty_object], name), "failed", None, empty_object, None, [], "not a read feed")

    def test_the_reads_feed_with_a_valid_manifest_fails_as_not_a_read_feed(self):
        manifest = json.loads((SAMPLE / "reads.json").read_text())
        read = self.read(READS, AT, 0, manifest)
        self.assert_row(self.row_for([read], READS), "failed", None, read, None, [], "not a read feed")


class NothingChanged(Picture):
    def test_the_input_list_is_unchanged_and_not_read_in_the_row_is_a_copy(self):
        read = self.good_read(FEED, AT)
        reads = [read]
        before = copy.deepcopy(reads)
        row = current_picture(reads, NOW, (FEED,))[FEED]
        self.assertEqual(reads, before)
        self.assertIsNot(row["not_read"], read[3]["not_read"])
        row["not_read"].append("changed")
        self.assertEqual(read[3]["not_read"], ["a/b"])
        again = current_picture(reads, NOW, (FEED,))[FEED]
        self.assertEqual(again["not_read"], ["a/b"])


from fell.core.picture import remember


class Remember(Picture):
    def test_two_good_reads_of_a_feed_leave_the_newer(self):
        older = self.good_read(FEED, EARLIER)
        newer = self.good_read(FEED, AT)
        self.assertEqual(remember([older, newer], [], NOW), [newer])

    def test_a_newer_failed_attempt_leaves_the_older_good_read_and_the_attempt_good_first(self):
        good = self.good_read(FEED, EARLIER)
        attempt = self.read(FEED, AT, 1, None)
        self.assertEqual(remember([good], [attempt], NOW), [good, attempt])
        self.assertEqual(remember([attempt], [good], NOW), [good, attempt])

    def test_an_older_failed_attempt_is_dropped(self):
        attempt = self.read(FEED, EARLIER, 1, None)
        good = self.good_read(FEED, AT)
        self.assertEqual(remember([attempt, good], [], NOW), [good])

    def test_a_feed_with_no_read_contributes_none_and_other_feeds_are_dropped(self):
        reads = [
            self.read("some-other-feed", AT, 0, {}),
            self.read(FEED, "yesterday", 0, copy.deepcopy(self.values[FEED])),
            self.good_read(SPEND, AT),
        ]
        self.assertEqual(remember(reads, [], NOW), [reads[2]])

    def test_the_order_follows_sample_kinds(self):
        plan = self.good_read(PLAN, AT)
        feed = self.good_read(FEED, AT)
        self.assertEqual(remember([plan, feed], [], NOW), [feed, plan])

    def test_five_rounds_of_six_reads_keep_at_most_six(self):
        kept = []
        fresh = []
        for round_number in range(1, 6):
            at = f"2031-03-05T11:{round_number:02d}:00Z"
            for feed in (FEED, SPEND, PLAN):
                kept.append(self.good_read(feed, at))
                fresh.append(self.read(feed, at, 1, None))
        result = remember(kept, fresh, NOW)
        self.assertLessEqual(len(result), 6)
        self.assertEqual(len(result), 6)
        self.assertEqual([read[0] for read in result], [FEED, FEED, SPEND, SPEND, PLAN, PLAN])

    def test_the_input_lists_are_unchanged(self):
        kept = [self.good_read(FEED, EARLIER)]
        fresh = [self.read(FEED, AT, 1, None)]
        before = (copy.deepcopy(kept), copy.deepcopy(fresh))
        remember(kept, fresh, NOW)
        self.assertEqual((kept, fresh), before)


if __name__ == "__main__":
    unittest.main()
