"""Tests of `fell.core.screens`: the views of the reads, by value on literals and on the sample.

`age_text`, `time_text` and `checkout_line` are tested on the cases the brief gives. `now_view` and
`work_view` are tested on the real sample at the sample's own `now`
(`2031-03-05T12:00:00Z`), and on hand-built values for the cases the sample does not show.
Rows that `current_picture` would refuse are written by hand as row dicts.
"""

import copy
import json
import unittest
from pathlib import Path

from fell.core.picture import current_picture
from fell.core.screens import age_text, checkout_line, now_view, time_text, work_view
from fell.core.shapes import parse_time
from fell.core.ticket import ticket_joins, ticket_view

SAMPLE = Path(__file__).resolve().parents[2] / "sample"

FEED = "work-status-both"
PLAN = "plan-view"

NOW_TEXT = "2031-03-05T12:00:00Z"
NOW = parse_time(NOW_TEXT)
BOTH_AT = "2031-03-05T11:58:30Z"
PLAN_AT = "2031-03-05T11:50:00Z"
PLAN_FAILED_AT = "2031-03-05T11:57:00Z"

VIEW_KEYS = [
    "all_clear", "attempt_at", "count", "items", "mode", "not_listed", "not_read", "notes",
    "others", "problem", "read_age", "read_at", "read_state", "tense",
]
ITEM_KEYS = [
    "kind", "labels", "lines", "number", "number_label", "prs", "since", "ticket_number",
    "ticket_url", "title", "wait_percent", "wait_seconds", "wait_text",
]
WORK_KEYS = [
    "attempt_at", "lanes", "loose", "mode", "not_read", "plan_attempt_at", "plan_problem",
    "plan_read_age", "plan_read_at", "plan_state", "problem", "read_age", "read_at", "read_state",
    "running", "sessions", "shown_tickets", "tense", "tickets_open",
]
ROW_KEYS = ["plan_mark", "prs", "session", "state_text", "ticket", "title", "waits"]
LANE_KEYS = ["counted", "done", "rows", "status", "title"]


def hand_row(value, at=BOTH_AT, feed=FEED):
    """A `current_picture` row written by hand, for a value the shape check would refuse."""
    read = (feed, at, 3, value)
    return {
        "state": "fresh", "good": read, "attempt": read,
        "good_age": NOW - parse_time(at), "not_read": [], "problem": None,
    }


def plan_ticket(number, state="building", title="A ticket"):
    text = "blocked by #1" if state == "blocked" else f"{state} now"
    return {"number": number, "title": title, "state": state, "state_text": text, "blocked_by": []}


def plan_goal(title, tickets):
    return {
        "title": title, "status": "building", "done": 0, "counted": len(tickets), "more": False,
        "empty": 0, "next": None, "tickets": tickets,
    }


class AgeText(unittest.TestCase):
    def test_the_cases_the_brief_gives(self):
        for seconds, expected in (
            (0, "under 1 min"), (59, "under 1 min"), (60, "1 min"), (3599, "59 min"),
            (3600, "1 h"), (3660, "1 h 1 min"), (9000, "2 h 30 min"), (70200, "19 h 30 min"),
            (180000, "50 h"),
        ):
            with self.subTest(seconds=seconds):
                self.assertEqual(age_text(seconds), expected)


class TimeText(unittest.TestCase):
    def test_the_cases_the_brief_gives(self):
        self.assertEqual(time_text(0), "1970-01-01T00:00:00Z")
        self.assertEqual(time_text(1930000000), "2031-02-27T23:06:40Z")
        self.assertEqual(time_text(951782400), "2000-02-29T00:00:00Z")

    def test_it_is_the_inverse_of_parse_time(self):
        for seconds in (0, 1930000000, 951782400, NOW, 86400 * 365 * 100):
            with self.subTest(seconds=seconds):
                self.assertEqual(parse_time(time_text(seconds)), seconds)


class CheckoutLine(unittest.TestCase):
    COMMIT7 = "a1b2c3d"
    COMMIT40 = "abcdef0123456789abcdef0123456789abcdef01"

    def test_level_with_origin(self):
        self.assertEqual(
            checkout_line(self.COMMIT7, 0),
            f"Home checkout at {self.COMMIT7}, level with origin/main as last fetched",
        )

    def test_behind_origin(self):
        self.assertEqual(
            checkout_line(self.COMMIT40, 3),
            f"Home checkout at {self.COMMIT40}, 3 behind origin/main as last fetched",
        )

    def test_behind_not_known(self):
        self.assertEqual(
            checkout_line(self.COMMIT7, None), f"Home checkout at {self.COMMIT7}, origin/main not known"
        )

    def test_not_read(self):
        self.assertEqual(checkout_line(None, 0), "Home checkout not read")

    def test_a_commit_that_is_not_7_to_40_hex_digits_is_not_read(self):
        for commit in ("abc", "GHIJKLM", "abcdef0123456789abcdef0123456789abcdef012", "", None, 7):
            with self.subTest(commit=commit):
                self.assertEqual(checkout_line(commit, 2), "Home checkout not read")

    def test_a_behind_that_is_a_bool_negative_or_not_an_int_is_not_known(self):
        for behind in (-1, True, "2", None):
            with self.subTest(behind=behind):
                self.assertEqual(
                    checkout_line(self.COMMIT7, behind),
                    f"Home checkout at {self.COMMIT7}, origin/main not known",
                )


class NowView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.value = json.loads((SAMPLE / "work-status-both.json").read_text())

    def setUp(self):
        self.value = copy.deepcopy(self.value)

    def sample_row(self):
        read = (FEED, BOTH_AT, 3, self.value)
        return current_picture([read], NOW, (FEED,))[FEED]

    def test_the_sample_row_at_the_samples_own_now(self):
        view = now_view(self.sample_row(), NOW)
        self.assertEqual(sorted(view), VIEW_KEYS)
        self.assertEqual(view["mode"], "items")
        self.assertEqual(view["count"], 4)
        self.assertEqual([item["number"] for item in view["items"]], [5012, 5017, 5041, 5021])
        self.assertEqual([item["wait_text"] for item in view["items"]], ["19 h 30 min", "4 h", "2 h 50 min", None])
        self.assertEqual([item["wait_percent"] for item in view["items"]], [100, 21, 15, None])
        self.assertEqual(view["tense"], "present")
        self.assertEqual(view["all_clear"], False)
        self.assertEqual(view["read_at"], BOTH_AT)
        self.assertEqual(view["attempt_at"], BOTH_AT)
        self.assertEqual(view["read_age"], "1 min")
        self.assertEqual(view["read_state"], "fresh")
        self.assertEqual(view["problem"], None)
        self.assertEqual(view["not_read"], ["sample-org/sample-extras"])
        self.assertEqual(view["not_listed"], "a few items were not listed")
        self.assertEqual(
            view["notes"],
            [{"kind": "not read in full", "lines": ["the list stopped at its limit; more items exist"]}],
        )
        for item in view["items"]:
            self.assertEqual(sorted(item), ITEM_KEYS)

    def test_the_sample_pull_request_item(self):
        view = now_view(self.sample_row(), NOW)
        item = [item for item in view["items"] if item["number"] == 5041][0]
        self.assertEqual(item["kind"], "merge a pull request")
        self.assertEqual(item["number_label"], "PR 5041")
        self.assertEqual(item["ticket_number"], 5011)
        self.assertEqual(item["ticket_url"], "https://github.com/sample-org/sample-home/issues/5011")
        self.assertEqual(item["prs"], [{
            "number": 5041, "state": "open", "repository": "sample-org/sample-home",
            "url": "https://example.com/sample-org/sample-home/pull/5041",
        }])
        for number in (5012, 5017, 5021):
            other = [item for item in view["items"] if item["number"] == number][0]
            self.assertEqual(other["prs"], [])
            self.assertEqual(other["number_label"], str(number))

    def test_a_non_pull_request_number_label_is_the_number_as_text(self):
        view = now_view(self.sample_row(), NOW)
        self.assertEqual(
            [(item["number"], item["number_label"]) for item in view["items"]],
            [(5012, "5012"), (5017, "5017"), (5041, "PR 5041"), (5021, "5021")],
        )

    def test_an_all_clear_view(self):
        self.value["needs"] = []
        self.value["not_read"] = []
        read = (FEED, BOTH_AT, 3, self.value)
        view = now_view(current_picture([read], NOW, (FEED,))[FEED], NOW)
        self.assertEqual((view["mode"], view["tense"], view["all_clear"]), ("empty", "present", True))
        self.assertEqual(view["items"], [])
        self.assertEqual(view["count"], 0)
        self.value["not_read"] = ["sample-org/sample-extras"]
        read = (FEED, BOTH_AT, 3, self.value)
        view = now_view(current_picture([read], NOW, (FEED,))[FEED], NOW)
        self.assertEqual((view["mode"], view["all_clear"]), ("empty", False))

    def test_a_stale_and_a_failed_row_are_past(self):
        read = (FEED, BOTH_AT, 0, self.value)
        stale = current_picture([read], parse_time(BOTH_AT) + 541, (FEED,))[FEED]
        self.assertEqual((now_view(stale, parse_time(BOTH_AT) + 541)["tense"], stale["state"]), ("past", "stale"))
        failed = current_picture(
            [(FEED, PLAN_AT, 0, self.value), (FEED, PLAN_FAILED_AT, 1, None)], NOW, (FEED,)
        )[FEED]
        view = now_view(failed, NOW)
        self.assertEqual(view["tense"], "past")
        self.assertEqual((view["read_state"], view["read_at"], view["attempt_at"]), ("failed", PLAN_AT, PLAN_FAILED_AT))
        self.assertGreater(parse_time(view["attempt_at"]), parse_time(view["read_at"]))
        self.assertEqual(view["read_age"], "10 min")

    def test_no_read_is_unread(self):
        row = current_picture([], NOW, (FEED,))[FEED]
        view = now_view(row, NOW)
        self.assertEqual(view["mode"], "unread")
        self.assertEqual(view["items"], [])
        self.assertEqual(view["read_at"], None)
        self.assertEqual(view["attempt_at"], None)
        self.assertEqual(view["read_age"], None)
        self.assertEqual(view["notes"], [])
        self.assertEqual(view["not_listed"], None)
        self.assertEqual(view["all_clear"], False)

    def test_two_needs_with_the_same_since_come_out_by_number(self):
        self.value["needs"] = [
            {"section": "release", "number": 7, "title": "B", "labels": [], "lines": [], "since": "2031-03-05T08:00:00Z"},
            {"section": "release", "number": 3, "title": "A", "labels": [], "lines": [], "since": "2031-03-05T08:00:00Z"},
        ]
        view = now_view(hand_row(self.value), NOW)
        self.assertEqual([item["number"] for item in view["items"]], [3, 7])

    def test_a_since_later_than_now_has_no_wait(self):
        self.value["needs"] = [
            {"section": "release", "number": 3, "title": "A", "labels": [], "lines": [], "since": "2031-03-05T13:00:00Z"},
            {"section": "release", "number": 4, "title": "B", "labels": [], "lines": [], "since": "2031-03-05T14:00:00Z"},
        ]
        view = now_view(hand_row(self.value), NOW)
        self.assertEqual([item["wait_seconds"] for item in view["items"]], [0, 0])
        self.assertEqual([item["wait_text"] for item in view["items"]], ["under 1 min", "under 1 min"])
        self.assertEqual([item["wait_percent"] for item in view["items"]], [0, 0])

    def test_a_pull_request_need_with_no_launch_has_no_ticket(self):
        self.value["launches"] = []
        self.value["needs"] = [
            {"section": "merge a pull request", "number": 5041, "title": "A", "labels": [], "lines": [], "since": None},
        ]
        item = now_view(hand_row(self.value), NOW)["items"][0]
        self.assertEqual((item["ticket_number"], item["ticket_url"], item["prs"]), (None, None, []))

    def test_a_pull_request_of_another_repository_has_no_ticket(self):
        self.value["launches"] = [{
            "ticket": 5011, "closed": False, "role": "builder", "model": "m", "state": "running",
            "start": BOTH_AT, "end": None, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None,
            "prs": [{"number": 5041, "state": "open", "draft": False, "opened": None, "ended": None,
                     "url": "https://example.com/other/pull/5041", "repository": "other-org/other-home"}],
        }]
        self.value["needs"] = [
            {"section": "merge a pull request", "number": 5041, "title": "A", "labels": [], "lines": [], "since": None},
        ]
        item = now_view(hand_row(self.value), NOW)["items"][0]
        self.assertEqual((item["ticket_number"], item["ticket_url"], item["prs"]), (None, None, []))

    def test_a_pull_request_of_two_launches_is_listed_once_from_the_first(self):
        self.value["needs"] = [
            {"section": "release", "number": 5001, "title": "A", "labels": [], "lines": [], "since": None},
        ]
        self.value["launches"] = [
            {"ticket": 5001, "closed": False, "role": "builder", "model": "m", "state": "ended",
             "start": BOTH_AT, "end": BOTH_AT, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None,
             "prs": [{"number": 5002, "state": "merged", "draft": False, "opened": None, "ended": None,
                      "url": "https://example.com/first", "repository": "sample-org/sample-home"}]},
            {"ticket": 5001, "closed": False, "role": "builder", "model": "m", "state": "ended",
             "start": BOTH_AT, "end": BOTH_AT, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None,
             "prs": [{"number": 5002, "state": "merged", "draft": False, "opened": None, "ended": None,
                      "url": "https://example.com/again", "repository": "sample-org/sample-home"},
                     {"number": 5003, "state": "open", "draft": False, "opened": None, "ended": None,
                      "url": "javascript:x", "repository": "sample-org/sample-home"}]},
        ]
        item = now_view(hand_row(self.value), NOW)["items"][0]
        self.assertEqual(item["prs"], [
            {"number": 5002, "state": "merged", "repository": "sample-org/sample-home", "url": "https://example.com/first"},
            {"number": 5003, "state": "open", "repository": "sample-org/sample-home", "url": "javascript:x"},
        ])

    def test_a_url_that_is_missing_or_not_a_string_is_none_but_is_carried_otherwise(self):
        self.value["needs"] = [
            {"section": "release", "number": 5001, "title": "A", "labels": [], "lines": [], "since": None},
        ]
        self.value["launches"] = [{
            "ticket": 5001, "closed": False, "role": "builder", "model": "m", "state": "ended",
            "start": BOTH_AT, "end": BOTH_AT, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None,
            "prs": [{"number": 5002, "state": "open", "repository": "sample-org/sample-home"},
                    {"number": 5003, "state": None, "url": 7, "repository": "sample-org/sample-home"}],
        }]
        item = now_view(hand_row(self.value), NOW)["items"][0]
        self.assertEqual(item["prs"], [
            {"number": 5002, "state": "open", "repository": "sample-org/sample-home", "url": None},
            {"number": 5003, "state": None, "repository": "sample-org/sample-home", "url": None},
        ])

    def test_the_ticket_url_needs_exactly_two_plain_names(self):
        def view_for(repo):
            self.value["repo"] = repo
            self.value["needs"] = [
                {"section": "merge a pull request", "number": 5041, "title": "A", "labels": [], "lines": [], "since": None},
            ]
            self.value["launches"] = [{
                "ticket": 5001, "closed": False, "role": "builder", "model": "m", "state": "running",
                "start": BOTH_AT, "end": None, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None,
                "prs": [{"number": 5041, "state": "open", "draft": False, "opened": None, "ended": None,
                         "url": "https://example.com/x", "repository": repo}],
            }]
            return now_view(hand_row(self.value), NOW)["items"][0]

        for repo in ("a b/c", "a/..", "a/b/c", "a", "a/.", "a//c"):
            with self.subTest(repo=repo):
                item = view_for(repo)
                self.assertEqual(item["ticket_number"], 5001)
                self.assertEqual(item["ticket_url"], None)
        self.assertEqual(view_for("a-b/c.d_e")["ticket_url"], "https://github.com/a-b/c.d_e/issues/5001")


class WorkView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.both_value = json.loads((SAMPLE / "work-status-both.json").read_text())
        cls.plan_value = json.loads((SAMPLE / "plan-view.json").read_text())

    def setUp(self):
        self.both_value = copy.deepcopy(self.both_value)
        self.plan_value = copy.deepcopy(self.plan_value)

    def rows(self, work_reads=None, plan_reads=None):
        if work_reads is None:
            work_reads = [(FEED, BOTH_AT, 3, self.both_value)]
        if plan_reads is None:
            plan_reads = [(PLAN, PLAN_AT, 0, self.plan_value), (PLAN, PLAN_FAILED_AT, 1, None)]
        return (
            current_picture(work_reads, NOW, (FEED,))[FEED],
            current_picture(plan_reads, NOW, (PLAN,))[PLAN],
        )

    def sample_view(self):
        both_row, plan_row = self.rows()
        return work_view(both_row, plan_row, NOW)

    def row_of(self, lanes, ticket):
        for lane in lanes:
            for row in lane["rows"]:
                if row["ticket"] == ticket:
                    return row
        return None

    def test_the_sample(self):
        view = self.sample_view()
        self.assertEqual(sorted(view), WORK_KEYS)
        self.assertEqual(view["mode"], "shown")
        self.assertEqual(view["tense"], "present")
        self.assertEqual(view["sessions"], 4)
        self.assertEqual(view["running"], {"claude": 2, "codex": 1, "unknown": 1})
        self.assertEqual([lane["title"] for lane in view["lanes"]],
                         ["Seed catalogue (lane A)", "Shelf labels (lane B)", "Greenhouse log (lane C)"])
        self.assertEqual(view["tickets_open"], 8)
        self.assertEqual(view["shown_tickets"], {5011, 5012, 5013, 5016, 5017, 5018, 5021, 5022})
        self.assertEqual(view["loose"], [])
        for lane in view["lanes"]:
            self.assertEqual(sorted(lane), LANE_KEYS)
            for row in lane["rows"]:
                self.assertEqual(sorted(row), ROW_KEYS)
        self.assertEqual(view["plan_state"], "failed")
        self.assertEqual(view["plan_read_at"], PLAN_AT)
        self.assertEqual(view["plan_attempt_at"], PLAN_FAILED_AT)
        self.assertEqual(view["plan_read_age"], "10 min")
        self.assertEqual(view["plan_problem"], "exit 1")

    def test_the_sample_rows_5011_and_5012(self):
        view = self.sample_view()
        row = self.row_of(view["lanes"], 5011)
        self.assertEqual(row["plan_mark"], "moving")
        self.assertEqual(row["state_text"], "building now")
        self.assertEqual(row["session"], {"role": "builder", "model": "claude-sample-1", "state": "running", "age_text": "2 h 30 min"})
        self.assertEqual(row["prs"], [{
            "number": 5041, "state": "open", "repository": "sample-org/sample-home",
            "url": "https://example.com/sample-org/sample-home/pull/5041",
        }])
        self.assertEqual(row["waits"], [{"kind": "merge a pull request", "wait_text": "2 h 50 min"}])
        row = self.row_of(view["lanes"], 5012)
        self.assertEqual(row["plan_mark"], "moving")
        self.assertEqual(row["waits"], [{"kind": "answer a question", "wait_text": "19 h 30 min"}])
        self.assertEqual(row["session"], None)

    def test_the_sample_marks_come_from_the_plan_state(self):
        view = self.sample_view()
        marks = {row["ticket"]: row["plan_mark"] for lane in view["lanes"] for row in lane["rows"]}
        self.assertEqual((marks[5011], marks[5012], marks[5013], marks[5017]), ("moving", "moving", "blocked", "none"))

    def test_the_marks_of_the_table_and_nothing_else(self):
        self.plan_value["period"]["goals"] = [
            plan_goal("All", [
                plan_ticket(1, "building"), plan_ticket(2, "shaping"), plan_ticket(3, "review"),
                plan_ticket(4, "blocked"), plan_ticket(5, "done"), plan_ticket(6, "ready"),
                plan_ticket(7, "released"), plan_ticket(8, "shaped"), plan_ticket(9, "outline"),
            ]),
        ]
        both_row, plan_row = self.rows()
        view = work_view(both_row, plan_row, NOW)
        marks = {row["ticket"]: row["plan_mark"] for row in view["lanes"][0]["rows"]}
        self.assertEqual(marks, {
            1: "moving", 2: "moving", 3: "moving", 4: "blocked", 5: "done",
            6: "none", 7: "none", 8: "none", 9: "none",
        })

    def test_no_plan_read_leaves_every_running_ticket_loose(self):
        both_row, plan_row = self.rows(plan_reads=[])
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual(view["lanes"], [])
        self.assertEqual([row["ticket"] for row in view["loose"]], [5011, 5016, 5021, 5018])
        self.assertEqual(view["plan_state"], "none")
        self.assertEqual(view["tickets_open"], 0)
        for row in view["loose"]:
            self.assertIs(row["title"], None)
            self.assertIs(row["state_text"], None)
            self.assertIs(row["plan_mark"], None)
        row = [row for row in view["loose"] if row["ticket"] == 5021][0]
        self.assertEqual(row["waits"], [{"kind": "session waiting on a tool call", "wait_text": None}])

    def test_a_null_period_leaves_every_running_ticket_loose(self):
        self.plan_value["period"] = None
        both_row, plan_row = self.rows()
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual(view["lanes"], [])
        self.assertEqual([row["ticket"] for row in view["loose"]], [5011, 5016, 5021, 5018])

    def test_no_work_read_is_unread_and_keeps_the_plan_lanes(self):
        both_row, plan_row = self.rows(work_reads=[])
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual(view["mode"], "unread")
        self.assertEqual((view["running"], view["sessions"], view["loose"]), (None, None, []))
        self.assertEqual(view["read_at"], None)
        self.assertEqual([lane["title"] for lane in view["lanes"]],
                         ["Seed catalogue (lane A)", "Shelf labels (lane B)", "Greenhouse log (lane C)"])
        for lane in view["lanes"]:
            for row in lane["rows"]:
                self.assertEqual((row["waits"], row["session"], row["prs"]), ([], None, []))

    def test_a_ticket_in_two_goals_is_shown_once_and_an_emptied_goal_is_not_a_lane(self):
        self.plan_value["period"]["goals"] = [
            plan_goal("First", [plan_ticket(5001), plan_ticket(5002)]),
            plan_goal("Second", [plan_ticket(5001), plan_ticket(5002), plan_ticket(5003)]),
            plan_goal("Third", [plan_ticket(5001), plan_ticket(5002)]),
        ]
        both_row, plan_row = self.rows()
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual([lane["title"] for lane in view["lanes"]], ["First", "Second"])
        self.assertEqual([row["ticket"] for row in view["lanes"][0]["rows"]], [5001, 5002])
        self.assertEqual([row["ticket"] for row in view["lanes"][1]["rows"]], [5003])
        self.assertEqual(view["tickets_open"], 3)

    def test_two_running_launches_of_one_loose_ticket_give_the_later_session(self):
        self.both_value["launches"] = [
            {"ticket": 5001, "closed": False, "role": "builder", "model": "first-model", "state": "running",
             "start": "2031-03-05T09:00:00Z", "end": None, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None, "prs": []},
            {"ticket": 5001, "closed": False, "role": "reviewer", "model": "second-model", "state": "running",
             "start": "2031-03-05T10:00:00Z", "end": None, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None, "prs": []},
        ]
        both_row, plan_row = self.rows(plan_reads=[])
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual(len(view["loose"]), 1)
        self.assertEqual(view["loose"][0]["session"],
                         {"role": "reviewer", "model": "second-model", "state": "running", "age_text": "2 h"})

    def test_a_launch_that_starts_after_now_has_no_age_yet(self):
        self.both_value["launches"] = [
            {"ticket": 5001, "closed": False, "role": "builder", "model": "m", "state": "running",
             "start": "2031-03-05T12:30:00Z", "end": None, "minutes": 1, "to_pr_minutes": None, "in_pr_minutes": None, "prs": []},
        ]
        both_row, plan_row = self.rows(plan_reads=[])
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual(view["loose"][0]["session"]["age_text"], "under 1 min")

    def test_a_stale_or_failed_work_row_is_past(self):
        read = (FEED, BOTH_AT, 0, self.both_value)
        stale_now = parse_time(BOTH_AT) + 541
        both_row, plan_row = self.rows(work_reads=[read])
        both_row = current_picture([read], stale_now, (FEED,))[FEED]
        view = work_view(both_row, plan_row, stale_now)
        self.assertEqual(view["tense"], "past")
        failed_reads = [(FEED, BOTH_AT, 0, self.both_value), (FEED, "2031-03-05T11:59:30Z", 1, None)]
        both_row, plan_row = self.rows(work_reads=failed_reads)
        view = work_view(both_row, plan_row, NOW)
        self.assertEqual((view["mode"], view["tense"]), ("shown", "past"))

    def test_a_waits_of_a_ticket_with_two_items_keeps_the_view_order(self):
        self.both_value["needs"] = [
            {"section": "answer a question", "number": 5011, "title": "A", "labels": [], "lines": [], "since": "2031-03-05T08:00:00Z"},
            {"section": "release", "number": 5011, "title": "B", "labels": [], "lines": [], "since": None},
        ]
        both_row, plan_row = self.rows()
        view = work_view(both_row, plan_row, NOW)
        row = self.row_of(view["lanes"], 5011)
        self.assertEqual(row["waits"], [
            {"kind": "answer a question", "wait_text": "4 h"},
            {"kind": "release", "wait_text": None},
        ])


def need(section, number, since):
    return {"section": section, "number": number, "title": "A need", "labels": [], "lines": [], "since": since}


def pull(number, repository="sample-org/sample-home"):
    return {
        "number": number, "state": "open", "draft": False, "opened": None, "ended": None,
        "url": "https://example.com/p", "repository": repository,
    }


def launch(ticket, prs=(), state="running", start="2031-03-05T09:00:00Z"):
    return {
        "ticket": ticket, "closed": False, "role": "builder", "model": "sample-model", "state": state,
        "start": start, "end": None if state == "running" else "2031-03-05T10:00:00Z", "minutes": 1,
        "to_pr_minutes": None, "in_pr_minutes": None, "prs": list(prs),
    }


class MoreCasesOfTheOrderAndTheWords(unittest.TestCase):
    """Cases added after breaking the code by hand: each rule below was broken in a scratch copy and the
    tests above stayed green until these were added."""

    @classmethod
    def setUpClass(cls):
        cls.both = json.loads((SAMPLE / "work-status-both.json").read_text())
        cls.plan = json.loads((SAMPLE / "plan-view.json").read_text())

    def setUp(self):
        self.both = copy.deepcopy(self.both)
        self.plan = copy.deepcopy(self.plan)

    def now_items(self, needs, launches=()):
        self.both["needs"] = needs
        self.both["launches"] = list(launches)
        return now_view(hand_row(self.both), NOW)["items"]

    def test_the_earlier_since_comes_first_whatever_the_number(self):
        items = self.now_items([need("release", 3, "2031-03-05T10:00:00Z"), need("release", 7, "2031-03-05T08:00:00Z")])
        self.assertEqual([item["number"] for item in items], [7, 3])

    def test_items_without_a_time_come_last_by_number(self):
        items = self.now_items([
            need("release", 2, None), need("release", 8, "2031-03-05T10:00:00Z"), need("release", 1, None),
        ])
        self.assertEqual([item["number"] for item in items], [8, 1, 2])

    def test_the_percent_of_every_wait_zero_and_of_an_item_with_no_time(self):
        items = self.now_items([need("release", 1, "2031-03-05T12:00:00Z"), need("release", 2, None)])
        self.assertEqual([item["wait_percent"] for item in items], [0, None])

    def test_the_longest_wait_is_taken_among_items_with_a_time_and_rounds_half_up(self):
        # waits of 8 and 1 seconds: 1 of 8 is 12.5 percent, which rounds to 13
        items = self.now_items([
            need("release", 1, "2031-03-05T11:59:52Z"), need("release", 2, "2031-03-05T11:59:59Z"), need("release", 3, None),
        ])
        self.assertEqual([item["wait_percent"] for item in items], [100, 13, None])

    def test_a_stale_empty_read_is_not_all_clear(self):
        self.both["needs"] = []
        self.both["not_read"] = []
        read = (FEED, "2031-03-05T11:00:00Z", 0, self.both)
        view = now_view(current_picture([read], NOW, (FEED,))[FEED], NOW)
        self.assertEqual((view["mode"], view["read_state"], view["tense"], view["all_clear"]), ("empty", "stale", "past", False))

    def test_a_failed_read_with_no_good_one_is_unread_and_past(self):
        read = (FEED, "2031-03-05T11:59:00Z", 2, None)
        view = now_view(current_picture([read], NOW, (FEED,))[FEED], NOW)
        self.assertEqual((view["mode"], view["tense"], view["problem"], view["read_at"]), ("unread", "past", "exit 2", None))
        self.assertEqual(view["attempt_at"], "2031-03-05T11:59:00Z")

    def test_a_failed_read_names_the_attempt_later_than_the_good_read(self):
        reads = [(FEED, "2031-03-05T11:30:00Z", 0, self.both), (FEED, "2031-03-05T11:59:00Z", 1, None)]
        view = now_view(current_picture(reads, NOW, (FEED,))[FEED], NOW)
        self.assertEqual((view["read_at"], view["attempt_at"], view["tense"]), ("2031-03-05T11:30:00Z", "2031-03-05T11:59:00Z", "past"))

    def test_a_pull_request_not_checked_is_a_pull_request_section(self):
        items = self.now_items([need("pull request, not checked", 77, None)], [launch(5, prs=[pull(77)])])
        self.assertEqual((items[0]["number_label"], items[0]["ticket_number"]), ("PR 77", 5))

    def test_the_same_pull_request_number_in_two_repositories_is_two_pull_requests(self):
        launches = [launch(5, prs=[pull(10)]), launch(5, state="ended", prs=[pull(10, "sample-org/other"), pull(10)])]
        items = self.now_items([need("release", 5, None)], launches)
        self.assertEqual([p["repository"] for p in items[0]["prs"]], ["sample-org/sample-home", "sample-org/other"])

    def test_an_upper_case_commit_is_not_read(self):
        self.assertEqual(checkout_line("ABCDEF1", 0), "Home checkout not read")
        self.assertEqual(checkout_line("abcdef1", 0), "Home checkout at abcdef1, level with origin/main as last fetched")

    def test_the_waits_of_a_row_follow_the_order_of_the_items_not_of_the_kinds(self):
        self.plan["period"]["goals"] = [plan_goal("Only", [plan_ticket(5)])]
        self.both["needs"] = [need("answer a question", 5, "2031-03-05T10:00:00Z"), need("release", 5, "2031-03-05T09:00:00Z")]
        self.both["launches"] = []
        view = work_view(hand_row(self.both), hand_row(self.plan, feed=PLAN), NOW)
        self.assertEqual(view["lanes"][0]["rows"][0]["waits"], [
            {"kind": "release", "wait_text": "3 h"}, {"kind": "answer a question", "wait_text": "2 h"},
        ])

    def test_a_session_that_starts_after_now_is_under_one_minute_old_in_a_loose_row(self):
        self.both["launches"] = [launch(6, start="2031-03-05T12:30:00Z")]
        view = work_view(hand_row(self.both), current_picture([], NOW, (PLAN,))[PLAN], NOW)
        self.assertEqual(view["loose"][0]["session"]["age_text"], "under 1 min")


def listed(section, number, since, for_owner=None):
    """A need row; without `for_owner` the key is left out."""
    row = need(section, number, since)
    if for_owner is not None:
        row["for_owner"] = for_owner
    return row


class RowsNotForTheOwner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.both = json.loads((SAMPLE / "work-status-both.json").read_text())
        cls.plan = json.loads((SAMPLE / "plan-view.json").read_text())

    def setUp(self):
        self.both = copy.deepcopy(self.both)
        self.plan = copy.deepcopy(self.plan)
        self.both["not_read"] = []
        self.both["launches"] = []

    def row(self, needs, at=BOTH_AT):
        self.both["needs"] = needs
        return current_picture([(FEED, at, 0, self.both)], NOW, (FEED,))[FEED]

    def test_a_false_row_is_in_others_and_every_other_row_is_counted(self):
        view = now_view(self.row([
            listed("release", 1, "2031-03-05T08:00:00Z", False),
            listed("release", 2, "2031-03-05T09:00:00Z", True),
            listed("release", 3, "2031-03-05T10:00:00Z"),
            listed("a section nothing knows", 4, None),
        ]), NOW)
        self.assertEqual(view.get("count"), 3)
        self.assertEqual([item["number"] for item in view["items"]], [2, 3, 4])
        self.assertEqual([item["number"] for item in view.get("others", [])], [1])
        self.assertEqual(sorted(view["others"][0]), ITEM_KEYS)

    def test_others_are_ordered_as_the_counted_rows_are(self):
        view = now_view(self.row([
            listed("release", 5, None, False),
            listed("release", 9, "2031-03-05T10:00:00Z", False),
            listed("release", 7, "2031-03-05T08:00:00Z", False),
            listed("release", 3, None, False),
        ]), NOW)
        self.assertEqual([item["number"] for item in view.get("others", [])], [7, 9, 3, 5])

    def test_every_row_false_is_empty_and_keeps_the_rows(self):
        needs = [listed("release", 1, "2031-03-05T08:00:00Z", False)]
        view = now_view(self.row(needs), NOW)
        self.assertEqual(
            (view["mode"], view.get("count"), view["items"], view["all_clear"], view["tense"]),
            ("empty", 0, [], True, "present"),
        )
        self.assertEqual([item["number"] for item in view.get("others", [])], [1])
        self.both["not_read"] = ["sample-org/sample-extras"]
        view = now_view(self.row(needs), NOW)
        self.assertEqual((view["mode"], view["all_clear"]), ("empty", False))
        self.both["not_read"] = []
        view = now_view(self.row(needs, at="2031-03-05T11:00:00Z"), NOW)
        self.assertEqual((view["mode"], view["tense"], view["all_clear"]), ("empty", "past", False))
        self.assertEqual([item["number"] for item in view.get("others", [])], [1])

    def test_no_read_has_no_others(self):
        view = now_view(current_picture([], NOW, (FEED,))[FEED], NOW)
        self.assertEqual(view.get("others"), [])

    def test_a_false_row_waits_in_neither_the_work_view_nor_the_ticket_joins(self):
        self.plan["period"]["goals"] = [plan_goal("Only", [plan_ticket(5)])]
        row = self.row([listed("release", 5, "2031-03-05T08:00:00Z", False), listed("launch", 6, None, False)])
        self.both["launches"] = [launch(6)]
        view = work_view(row, hand_row(self.plan, feed=PLAN), NOW)
        self.assertEqual(view["mode"], "shown")
        self.assertEqual([r["waits"] for r in view["lanes"][0]["rows"]], [[]])
        self.assertEqual([r["waits"] for r in view["loose"]], [[]])
        plan_rows, waits = ticket_joins(5, {"good": None}, row, now_view(row, NOW))
        page = ticket_view(None, None, plan_rows, waits, NOW, number=5)
        self.assertEqual((page["work_words"], page["waits"]), ("listed on Now, not waiting on you", []))
        _, waits = ticket_joins(9, {"good": None}, row, now_view(row, NOW))
        self.assertIsNone(waits)
        row = self.row([listed("release", 5, "2031-03-05T08:00:00Z")])
        _, waits = ticket_joins(5, {"good": None}, row, now_view(row, NOW))
        self.assertEqual(waits, [{"kind": "release", "wait_text": "4 h"}])

    def test_a_counted_pull_request_row_keeps_the_ticket_from_reading_as_not_waiting(self):
        self.both["launches"] = [launch(5, prs=[pull(77)])]
        for section in ("merge a pull request", "pull request, not checked"):
            with self.subTest(section=section):
                both = dict(self.both, needs=[
                    listed("dispatched", 5, None, False), listed(section, 77, None),
                ])
                row = hand_row(both)
                view = now_view(row, NOW)
                self.assertEqual((view.get("count"), view["items"][0]["ticket_number"]), (1, 5))
                _, waits = ticket_joins(5, {"good": None}, row, view)
                self.assertIsNone(waits)

    def test_the_wait_bars_of_the_counted_rows_are_scaled_to_the_counted_rows_only(self):
        items = now_view(self.row([
            listed("release", 1, "2031-03-01T08:00:00Z", False),
            listed("release", 2, "2031-03-05T08:00:00Z"),
            listed("release", 3, "2031-03-05T10:00:00Z"),
        ]), NOW)["items"]
        self.assertEqual([item["number"] for item in items], [2, 3])
        self.assertEqual(items[0]["wait_percent"], 100)


if __name__ == "__main__":
    unittest.main()
