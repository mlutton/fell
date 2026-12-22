"""Ticket decisions on read values and a supplied clock."""

import unittest

import sample_fixtures as fx
from fell.core.picture import NOT_JSON, current_picture
from fell.core.screens import now_view
from fell.core.shapes import SAMPLE_KINDS, parse_time
from fell.core.ticket import ticket_joins, ticket_number, ticket_read_problem, ticket_view

NOW = parse_time("2031-03-05T12:00:00Z")


class TicketView(unittest.TestCase):
    def test_partial_exit_without_a_missing_part_is_refused_pin(self):
        value = fx.ticket_reads()[5011]
        self.assertEqual(ticket_read_problem((3, value), 5011, NOW), "exit 3 with nothing listed as not read")

    def test_direct_waits_exclude_pr_needs_even_if_they_map_to_the_ticket_pin(self):
        items = [
            {"ticket_number": 5011, "kind": kind, "wait_text": None}
            for kind in ("merge a pull request", "pull request, not checked", "answer a question")
        ]
        _, waits = ticket_joins(5011, {"good": None}, {"good": True}, {"items": items})
        self.assertEqual(waits, [{"kind": "answer a question", "wait_text": None}])

    def test_number_checks_length_and_ascii_before_conversion(self):
        cases = (
            ("5012", 5012), ("1", 1), ("999999", 999999), ("", None),
            ("0", None), ("05012", None), ("1000000", None), ("7" * 7, None),
            ("5" * 5000, None), ("-1", None), ("+5", None), ("abc", None), ("5012/", None),
            ("٥٠١٢", None), ("５", None),
        )
        for value, expected in cases:
            with self.subTest(value=value[:8], length=len(value)):
                self.assertEqual(ticket_number(value), expected)

    def test_read_state_time_and_fallback(self):
        value = fx.ticket_reads()[5012]
        at = "2031-03-05T11:58:30Z"
        missing = fx.deep(value)
        del missing["ticket"]["labels"]
        cases = (
            ("fresh", (0, value), None, ("fresh", at, "1 min", None, [], True)),
            ("edge", (0, dict(value, read_at="2031-03-05T11:51:00Z")), None,
             ("fresh", "2031-03-05T11:51:00Z", "9 min", None, [], True)),
            ("stale", (0, dict(value, read_at="2031-03-05T11:50:59Z")), None,
             ("stale", "2031-03-05T11:50:59Z", "9 min", None, [], True)),
            ("exit", (1, value), None, ("failed", None, None, "exit 1", [], False)),
            ("empty", (0, None), None, ("failed", None, None, "no output", [], False)),
            ("not JSON", (0, NOT_JSON), None, ("failed", None, None, "not JSON", [], False)),
            ("exit with fallback", (1, value), (at, value), ("failed", at, "1 min", "exit 1", [], True)),
            ("empty with fallback", (0, None), (at, value), ("failed", at, "1 min", "no output", [], True)),
            ("not JSON with fallback", (0, NOT_JSON), (at, value), ("failed", at, "1 min", "not JSON", [], True)),
            ("shape", (0, missing), None,
             ("failed", None, None, "ticket.labels: missing key (wanted list)", [], False)),
            ("bool", (0, dict(value, number=True)), None,
             ("failed", None, None, "number: wanted int, got bool", [], False)),
            ("wrong ticket", (0, dict(value, number=5013)), None,
             ("failed", None, None, "read names a different ticket", [], False)),
            ("part", (3, dict(value, not_read=["comments"])), None, ("fresh", at, "1 min", None, ["comments"], True)),
            ("future", (0, dict(value, read_at="2031-03-05T12:00:01Z")), None,
             ("failed", None, None, "dated after now", [], False)),
        )
        for name, read, last, expected in cases:
            with self.subTest(name=name):
                view = ticket_view(read, last, None, None, NOW, number=5012)
                self.assertEqual(
                    (view["read_state"], view["read_at"], view["read_age"], view["problem"],
                     view["not_read"], view["ticket"] is not None), expected,
                )
                if expected[0] == "failed":
                    self.assertEqual(view["attempt_at"], "2031-03-05T12:00:00Z")

    def test_question_and_written_text(self):
        value = fx.ticket_reads()[5012]
        value["scope"].update(heading="Body", url="https://example.test/x", body="a\nb")
        open_view = ticket_view((0, value), None, None, None, NOW)
        self.assertEqual(open_view["question"]["age"], "19 h 30 min")
        self.assertFalse(open_view["question"]["answered"])
        self.assertEqual(
            (open_view["scope"]["heading"], open_view["scope"]["url"], open_view["scope"]["body"]),
            ("Body", "https://example.test/x", "a\nb"),
        )
        self.assertEqual(open_view["ticket_url"], "https://github.com/sample-org/sample-home/issues/5012")
        value["question"].update(answered=True, answer_url="https://example.test/answer")
        answered = ticket_view((0, value), None, None, None, NOW)["question"]
        self.assertEqual(answered, {"answered": True, "answer_url": "https://example.test/answer"})
        value.update(question=None, scope=None, newest=None)
        empty = ticket_view((0, value), None, None, None, NOW)
        self.assertEqual((empty["question"], empty["scope"], empty["newest"]), (None, None, None))

    def test_parameters_join_by_number_and_keep_sections_in_read_order(self):
        value = fx.ticket_reads()[5012]
        plan = fx.plan()
        first = fx.block("First", "building", [fx.ticket(5012, "review")])
        second = fx.block("Second", "planned", [fx.ticket(5012, "ready")])
        third = fx.block("Third", "review", [fx.ticket(5012, "review")])
        both = fx.both()
        both["needs"] = [
            fx.need("merge a pull request", 5012, "2031-03-05T08:00:00Z"),
            fx.need("pull request, not checked", 5012, None),
        ]
        cases = (
            ("unread", [], "plan not read", "work not read", [], []),
            ("absent", [first], "not in the plan read", "not in the work read", [], []),
            ("one section", [first], None, "not in the work read",
             [("First", "review")], []),
            ("three sections and two waits", [first, second, third], None, None,
             [("First", "review"), ("Second", "ready"), ("Third", "review")],
             [("answer a question", "2 h"), ("release", None)]),
        )
        for name, goals, plan_words, work_words, states, waits in cases:
            with self.subTest(name=name):
                plan["period"]["goals"] = [] if name == "absent" else goals
                work = fx.deep(both)
                if waits:
                    work["needs"].extend([
                        fx.need("release", 5012, None),
                        fx.need("answer a question", 5012, "2031-03-05T10:00:00Z"),
                    ])
                reads = [] if name == "unread" else [
                    ("plan-view", plan["read_at"], 0, plan),
                    ("work-status-both", work["read_at"], 0, work),
                ]
                picture = current_picture(reads, NOW, SAMPLE_KINDS)
                work_row = picture["work-status-both"]
                rows = ticket_joins(5012, picture["plan-view"], work_row, now_view(work_row, NOW))
                view = ticket_view((0, value), None, *rows, NOW)
                self.assertEqual((view["plan_words"], view["work_words"]), (plan_words, work_words))
                self.assertEqual([(item["section"], item["state_text"]) for item in view["plan"]], states)
                self.assertEqual([(item["kind"], item["wait_text"]) for item in view["waits"]], waits)
