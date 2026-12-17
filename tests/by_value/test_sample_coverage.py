"""The coverage check, the manifest check and the newest-read rule, by value on literals, and the real files against them."""

import json
import unittest
from pathlib import Path

import sample_fixtures as fx
from fell.core.sample_check import CASES, coverage_problems, manifest_problems
from fell.core.shapes import parse_time
from fell.core.source import newest_per_source

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
NOW = parse_time(fx.NOW)


def real_parsed():
    names = {"work-status-both": "work-status-both.json", "work-status-spend": "work-status-spend.json",
             "plan-view": "plan-view.json", "reads": "reads.json"}
    return {kind: json.loads((SAMPLE / name).read_text(encoding="utf-8")) for kind, name in names.items()}


def without_need(parsed, section):
    both = parsed["work-status-both"]
    both["needs"] = [item for item in both["needs"] if item["section"] != section]


def break_blocked(parsed):
    parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "ready")]


def break_stages(parsed):
    for goal, status in zip(parsed["plan-view"]["period"]["goals"], ("building", "building", "done")):
        goal["status"] = status


def break_stages_without_done(parsed):
    for goal, status in zip(parsed["plan-view"]["period"]["goals"], ("building", "review", "planned")):
        goal["status"] = status


def break_lanes(parsed):
    parsed["plan-view"]["period"]["goals"][2]["title"] = "Gamma (lane B)"


def break_lanes_no_running_ticket(parsed):
    parsed["plan-view"]["period"]["goals"][2]["tickets"] = [fx.ticket(5009, "ready")]


def break_public_pr(parsed):
    parsed["work-status-both"]["launches"][3]["prs"][0]["repository"] = fx.REPO


def break_public_pr_url(parsed):
    parsed["work-status-both"]["launches"][3]["prs"][0]["url"] = "https://example.com/sample-org/elsewhere/pull/5006"


def break_pr_not_read(parsed):
    pull = parsed["work-status-both"]["launches"][3]["prs"][1]
    pull.update({"state": "open", "draft": False, "opened": "2031-03-05T09:30:00Z"})


def break_limit_line(parsed):
    without_need(parsed, "not read in full")


def break_fresh(parsed):
    parsed["reads"]["reads"][0]["at"] = "2031-03-05T11:00:00Z"


def break_stale(parsed):
    parsed["reads"]["reads"][1]["at"] = "2031-03-05T11:30:00Z"


def break_failed(parsed):
    del parsed["reads"]["reads"][3]


BREAKS = (
    ("blocker-question", lambda parsed: without_need(parsed, "answer a question")),
    ("blocker-merge", lambda parsed: without_need(parsed, "merge a pull request")),
    ("blocker-release", lambda parsed: without_need(parsed, "release")),
    ("blocker-prompt", lambda parsed: without_need(parsed, "session waiting on a tool call")),
    ("blocker-blocked", break_blocked),
    ("goals-stages", break_stages),
    ("goals-stages", break_stages_without_done),
    ("lanes", break_lanes),
    ("lanes", break_lanes_no_running_ticket),
    ("public-pr", break_public_pr),
    ("public-pr", break_public_pr_url),
    ("pr-not-read", break_pr_not_read),
    ("limit-line", break_limit_line),
    ("read-fresh", break_fresh),
    ("read-stale", break_stale),
    ("read-failed", break_failed),
)


class Coverage(unittest.TestCase):
    def test_the_fixture_covers_all_thirteen_cases(self):
        self.assertEqual(len(CASES), 13)
        self.assertEqual(coverage_problems(fx.parsed(), NOW), [])

    def test_coverage_problems_names_each_missing_case(self):
        for case, change in BREAKS:
            with self.subTest(case=case, change=change.__name__ if hasattr(change, "__name__") else ""):
                parsed = fx.parsed()
                change(parsed)
                problems = coverage_problems(parsed, NOW)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(case, problems[0])

    def test_every_case_has_a_break_above(self):
        self.assertEqual({case for case, _ in BREAKS}, set(CASES))

    def test_an_empty_sample_misses_every_case(self):
        problems = coverage_problems({}, NOW)
        self.assertEqual(len(problems), 13, problems)
        for case in CASES:
            self.assertTrue(any(case in line for line in problems), case)

    def test_a_blocker_must_be_another_ticket_of_the_sample(self):
        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5005"])]
        self.assertIn("blocker-blocked", coverage_problems(parsed, NOW)[0])
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5998"])]
        self.assertIn("blocker-blocked", coverage_problems(parsed, NOW)[0])

    def test_the_freshness_edges_are_180_and_1800_seconds(self):
        cases = (
            (180, "read-fresh", False), (181, "read-fresh", True),
            (1800, "read-stale", True), (1801, "read-stale", False),
        )
        for age, case, missing in cases:
            with self.subTest(age=age, case=case):
                parsed = fx.parsed()
                seconds = NOW - age
                at = "2031-03-05T%02d:%02d:%02dZ" % (seconds // 3600 % 24, seconds // 60 % 60, seconds % 60)
                index = 0 if case == "read-fresh" else 1
                parsed["reads"]["reads"][index]["at"] = at
                self.assertEqual(any(case in line for line in coverage_problems(parsed, NOW)), missing)

    def test_a_failed_read_with_no_earlier_good_read_is_not_read_failed(self):
        parsed = fx.parsed()
        del parsed["reads"]["reads"][2]
        self.assertIn("read-failed", coverage_problems(parsed, NOW)[0])

    def test_a_read_after_now_is_not_fresh(self):
        parsed = fx.parsed()
        parsed["reads"]["reads"][0]["at"] = "2031-03-05T12:00:30Z"
        self.assertIn("read-fresh", coverage_problems(parsed, NOW)[0])

    def test_sample_covers_every_case(self):
        parsed = real_parsed()
        self.assertEqual(coverage_problems(parsed, parse_time(parsed["reads"]["now"])), [])


class Manifest(unittest.TestCase):
    def check(self, change):
        manifest, files = fx.reads(), fx.files()
        change(manifest, files)
        return manifest_problems(manifest, files)

    def test_the_fixture_manifest_matches_its_folder(self):
        self.assertEqual(manifest_problems(fx.reads(), fx.files()), [])

    def test_manifest_problems_refuses_exit_0_with_no_file(self):
        problems = self.check(lambda m, f: m["reads"][0].update(file=None))
        self.assertEqual(len(problems), 2, problems)  # the listing is empty too, so the file is "not listed"
        self.assertTrue(any("reads[0].file" in line and "bare file name" in line for line in problems), problems)

    def test_manifest_problems_refuses_exit_1_with_a_file(self):
        problems = self.check(lambda m, f: m["reads"][3].update(file="plan-view.json"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("reads[3].file", problems[0])

    def test_manifest_problems_refuses_exit_2_with_a_file(self):
        problems = self.check(lambda m, f: m["reads"][3].update(exit=2, file="plan-view.json"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("exit 2", problems[0])

    def test_manifest_problems_refuses_a_read_at_that_differs_from_the_file(self):
        problems = self.check(lambda m, f: m["reads"][0].update(at="2031-03-05T11:58:00Z"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("read_at", problems[0])

    def test_manifest_problems_refuses_exit_3_with_an_empty_not_read(self):
        problems = self.check(lambda m, f: m["reads"][0].update(exit=3))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("exit 3", problems[0])

    def test_manifest_problems_passes_exit_3_with_a_not_read(self):
        def change(manifest, files):
            manifest["reads"][0]["exit"] = 3
            files["work-status-both.json"]["not_read"] = ["sample-org/sample-extras"]

        self.assertEqual(self.check(change), [])

    def test_manifest_problems_refuses_exit_0_with_a_not_read(self):
        problems = self.check(lambda m, f: f["work-status-both.json"].update(not_read=["sample-org/sample-extras"]))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("exit 0", problems[0])

    def test_manifest_problems_refuses_a_listed_file_that_is_missing(self):
        def change(manifest, files):
            del files["plan-view.json"]

        problems = self.check(change)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("plan-view.json", problems[0])
        self.assertIn("not in the sample folder", problems[0])

    def test_manifest_problems_refuses_a_listed_file_that_is_not_json(self):
        def change(manifest, files):
            files["plan-view.json"] = ()

        problems = self.check(change)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(any("not in the sample folder" in line for line in problems), problems)

    def test_manifest_problems_refuses_a_file_that_is_not_listed(self):
        def change(manifest, files):
            files["extra.json"] = fx.plan()

        problems = self.check(change)
        self.assertEqual(problems, ["extra.json: a sample file that no read in reads.json lists"])

    def test_manifest_problems_refuses_a_file_that_is_not_json_unless_it_is_the_readme(self):
        def change(manifest, files):
            files["notes.txt"] = ()
            files["sub/"] = ()

        problems = self.check(change)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(all("unexpected file" in line for line in problems), problems)

    def test_manifest_problems_refuses_a_now_that_does_not_parse(self):
        for text in ("2031-03-05T12:00:00+00:00", "now", "", None):
            with self.subTest(text=text):
                problems = self.check(lambda m, f: m.update(now=text))
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(problems[0].startswith("now:"), problems)

    def test_manifest_problems_refuses_a_read_later_than_now(self):
        problems = self.check(lambda m, f: m["reads"][3].update(at="2031-03-05T12:00:01Z"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("later than now", problems[0])

    def test_manifest_problems_refuses_an_at_that_does_not_parse(self):
        problems = self.check(lambda m, f: m["reads"][3].update(at="soon"))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("reads[3].at", problems[0])

    def test_manifest_problems_refuses_a_file_name_that_leaves_the_folder(self):
        for name in ("../work-status-both.json", "sub/work-status-both.json", "/work-status-both.json"):
            with self.subTest(name=name):
                problems = self.check(lambda m, f: m["reads"][0].update(file=name))
                self.assertTrue(any("bare file name" in line for line in problems), problems)

    def test_manifest_problems_refuses_a_file_listed_for_another_source(self):
        problems = self.check(lambda m, f: m["reads"][0].update(file="plan-view.json"))
        self.assertTrue(any("is not the file of source" in line for line in problems), problems)

    def test_sample_manifest_matches_the_real_folder(self):
        parsed = real_parsed()
        files = {"README.md": ()}
        for kind, name in (("work-status-both", "work-status-both.json"), ("work-status-spend", "work-status-spend.json"),
                           ("plan-view", "plan-view.json")):
            files[name] = parsed[kind]
        names = sorted(path.name for path in SAMPLE.iterdir())
        self.assertEqual(names, sorted(list(files) + ["reads.json"]))
        self.assertEqual(manifest_problems(parsed["reads"], files), [])


class Newest(unittest.TestCase):
    def test_newest_per_source(self):
        reads = [
            ("plan-view", "2031-03-05T11:00:00Z", 0, "a"),
            ("plan-view", "2031-03-05T11:30:00Z", 3, "b"),
            ("plan-view", "2031-03-05T11:45:00Z", 1, None),
            ("work-status-both", "2031-03-05T10:00:00Z", 2, None),
            ("work-status-spend", "2031-03-05T09:00:00Z", 0, "c"),
            ("work-status-spend", "2031-03-05T08:00:00Z", 0, "d"),
        ]
        newest = newest_per_source(reads)
        self.assertEqual(newest["plan-view"], (reads[1], reads[2]))
        self.assertEqual(newest["work-status-both"], (None, reads[3]))
        self.assertEqual(newest["work-status-spend"], (reads[4], reads[4]))
        self.assertEqual(set(newest), {"plan-view", "work-status-both", "work-status-spend"})

    def test_newest_per_source_takes_the_later_in_the_list_at_the_same_time(self):
        first = ("plan-view", "2031-03-05T11:00:00Z", 0, "first")
        second = ("plan-view", "2031-03-05T11:00:00Z", 0, "second")
        self.assertEqual(newest_per_source([first, second])["plan-view"], (second, second))

    def test_newest_per_source_orders_by_time_not_by_position(self):
        late = ("plan-view", "2031-03-05T11:30:00Z", 0, "late")
        early = ("plan-view", "2031-03-05T11:00:00Z", 1, None)
        self.assertEqual(newest_per_source([late, early])["plan-view"], (late, late))

    def test_newest_per_source_leaves_out_a_read_with_a_bad_time(self):
        good = ("plan-view", "2031-03-05T11:00:00Z", 0, "x")
        bad = ("plan-view", "later", 0, "y")
        self.assertEqual(newest_per_source([good, bad]), {"plan-view": (good, good)})
        self.assertEqual(newest_per_source([bad]), {})

    def test_newest_per_source_of_nothing_is_nothing(self):
        self.assertEqual(newest_per_source([]), {})


if __name__ == "__main__":
    unittest.main()
