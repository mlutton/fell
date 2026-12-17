"""The consistency check of the sample files, by value on literals, and the real files against it."""

import json
import unittest
from pathlib import Path

import sample_fixtures as fx
from fell.core.sample_check import consistency_problems

SAMPLE = Path(__file__).resolve().parents[2] / "sample"


def real_parsed():
    names = {"work-status-both": "work-status-both.json", "work-status-spend": "work-status-spend.json",
             "plan-view": "plan-view.json", "reads": "reads.json"}
    return {kind: json.loads((SAMPLE / name).read_text(encoding="utf-8")) for kind, name in names.items()}


def only_rule(test, problems, rule):
    test.assertEqual(len(problems), 1, problems)
    test.assertTrue(problems[0].startswith(rule + ":"), problems)


class Consistency(unittest.TestCase):
    def test_the_fixture_is_consistent(self):
        self.assertEqual(consistency_problems(fx.parsed()), [])

    def test_consistency_problems_names_each_break(self):
        cases = []

        parsed = fx.parsed()
        parsed["work-status-both"]["running"]["claude"] = 2
        cases.append(("running", parsed))

        parsed = fx.parsed()
        parsed["work-status-both"]["running"] = {"claude": 1, "codex": 1, "unknown": 2}
        cases.append(("running", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["period"]["closed"]["total"] = 3
        cases.append(("closed-total", parsed))

        parsed = fx.parsed()
        parsed["work-status-both"]["needs"][0]["since"] = None
        cases.append(("since", parsed))

        parsed = fx.parsed()
        parsed["work-status-both"]["needs"][3]["since"] = "2031-03-05T08:00:00Z"
        cases.append(("since", parsed))

        parsed = fx.parsed()
        parsed["work-status-both"]["needs"][4]["since"] = "2031-03-05T08:00:00Z"
        cases.append(("since", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", [])]
        cases.append(("blocked", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"][0]["state_text"] = "waiting"
        cases.append(("blocked", parsed))

        parsed = fx.parsed()
        parsed["work-status-both"]["launches"][0]["end"] = "2031-03-05T09:50:00Z"
        parsed["work-status-both"]["running"] = {"claude": 0, "codex": 1, "unknown": 1}
        cases.append(("building", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5999"])]
        cases.append(("blocker-ref", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["junk"])]
        cases.append(("blocker-ref", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#"])]
        cases.append(("blocker-ref", parsed))

        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5001x"])]
        cases.append(("blocker-ref", parsed))

        for rule, parsed in cases:
            with self.subTest(rule=rule):
                only_rule(self, consistency_problems(parsed), rule)

    def test_a_blocker_that_is_a_full_url_passes(self):
        parsed = fx.parsed()
        url = "https://example.com/sample-org/sample-public/pull/5042"
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", [url])]
        self.assertEqual(consistency_problems(parsed), [])

    def test_a_blocker_that_is_a_bare_url_scheme_is_refused(self):
        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["https://"])]
        only_rule(self, consistency_problems(parsed), "blocker-ref")

    def test_two_blockers_are_joined_with_a_comma_and_a_space(self):
        parsed = fx.parsed()
        url = "https://example.com/sample-org/sample-public/pull/5042"
        blocked = fx.ticket(5005, "blocked", ["#5001", url])
        self.assertEqual(blocked["state_text"], f"blocked by #5001, {url}")
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [blocked]
        self.assertEqual(consistency_problems(parsed), [])
        blocked["state_text"] = f"blocked by #5001,{url}"
        only_rule(self, consistency_problems(parsed), "blocked")

    def test_a_blocked_ticket_inside_a_goal_or_a_next_block_is_checked_too(self):
        parsed = fx.parsed()
        parsed["plan-view"]["period"]["goals"][0]["tickets"].append(fx.ticket(5008, "blocked", ["#5999"]))
        parsed["plan-view"]["period"]["next"] = [fx.block("Later", "planned", [fx.ticket(5009, "blocked", ["#5998"])])]
        problems = consistency_problems(parsed)
        self.assertEqual(len(problems), 2, problems)

    def test_a_period_of_null_leaves_the_closed_rule_alone(self):
        parsed = fx.parsed()
        parsed["plan-view"]["period"] = None
        self.assertEqual(consistency_problems(parsed), [])

    def test_a_missing_file_leaves_its_rules_alone(self):
        parsed = fx.parsed()
        del parsed["work-status-both"]
        self.assertEqual(consistency_problems(parsed), [])

    def test_sample_is_consistent(self):
        self.assertEqual(consistency_problems(real_parsed()), [])


if __name__ == "__main__":
    unittest.main()
