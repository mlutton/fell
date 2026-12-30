"""The coverage check and the manifest check, by value on literals, and the real files against them."""

import json
import unittest
from pathlib import Path

import sample_fixtures as fx
from fell.core.picture import STALE_SECONDS, current_picture
from fell.core.sample_check import CASES, coverage_problems, manifest_problems, sample_problems
from fell.core.shapes import SAMPLE_KINDS, parse_time

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
NOW = parse_time(fx.NOW)


def real_parsed():
    names = {"work-status-both": "work-status-both.json", "work-status-spend": "work-status-spend.json",
             "plan-view": "plan-view.json", "reads": "reads.json"}
    parsed = {kind: json.loads((SAMPLE / name).read_text(encoding="utf-8")) for kind, name in names.items()}
    parsed["tickets"] = {
        int(path.stem[7:]): json.loads(path.read_text(encoding="utf-8"))
        for path in SAMPLE.glob("ticket-*.json")
    }
    return parsed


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


def break_not_for_owner(parsed):
    without_need(parsed, "shaped, waiting")


def break_fresh(parsed):
    parsed["reads"]["reads"][0]["at"] = "2031-03-05T11:00:00Z"


def break_stale(parsed):
    parsed["reads"]["reads"][1]["at"] = "2031-03-05T11:55:00Z"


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
    ("not-for-owner", break_not_for_owner),
    ("read-fresh", break_fresh),
    ("read-stale", break_stale),
    ("read-failed", break_failed),
    ("ticket-open-question", lambda parsed: parsed["tickets"].pop(5012)),
    ("ticket-scope-with-pull", lambda parsed: parsed["tickets"].pop(5011)),
    ("ticket-nothing-written", lambda parsed: parsed["tickets"].pop(5033)),
)


class Coverage(unittest.TestCase):
    def test_the_fixture_covers_all_seventeen_cases(self):
        self.assertEqual(len(CASES), 17)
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
        self.assertEqual(len(problems), 17, problems)
        for case in CASES:
            self.assertTrue(any(case in line for line in problems), case)

    def test_a_blocker_must_be_another_ticket_of_the_sample(self):
        parsed = fx.parsed()
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5005"])]
        self.assertIn("blocker-blocked", coverage_problems(parsed, NOW)[0])
        parsed["plan-view"]["components"][0]["in_no_feature"]["tickets"] = [fx.ticket(5005, "blocked", ["#5998"])]
        self.assertIn("blocker-blocked", coverage_problems(parsed, NOW)[0])

    def test_the_freshness_edges_are_stale_seconds_and_one_more(self):
        cases = (
            (STALE_SECONDS, "read-fresh", False), (STALE_SECONDS + 1, "read-fresh", True),
            (STALE_SECONDS, "read-stale", True), (STALE_SECONDS + 1, "read-stale", False),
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

    def test_each_read_case_is_missing_when_only_its_own_read_is_taken_out(self):
        for case, index in (("read-fresh", 0), ("read-stale", 1)):
            with self.subTest(case=case):
                parsed = fx.parsed()
                del parsed["reads"]["reads"][index]
                problems = coverage_problems(parsed, NOW)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(case, problems[0])
        parsed = fx.parsed()
        del parsed["reads"]["reads"][3]
        problems = coverage_problems(parsed, NOW)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("read-failed", problems[0])

    def test_the_real_sample_shows_fresh_stale_and_failed_by_three_different_feeds(self):
        parsed = real_parsed()
        manifest = parsed["reads"]
        reads = [
            (read["feed"], read["at"], read["exit"], parsed[read["feed"]] if read["file"] is not None else None)
            for read in manifest["reads"]
        ]
        rows = current_picture(reads, parse_time(manifest["now"]), SAMPLE_KINDS)
        self.assertEqual(
            {feed: (row["state"], row["good_age"], row["problem"]) for feed, row in rows.items()},
            {"work-status-both": ("fresh", 90, None), "work-status-spend": ("stale", 6300, None),
             "plan-view": ("failed", 600, "exit 1")},
        )
        self.assertEqual(rows["work-status-both"]["not_read"], ["sample-org/sample-extras"])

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

    def test_manifest_problems_refuses_a_file_listed_for_another_feed(self):
        problems = self.check(lambda m, f: m["reads"][0].update(file="plan-view.json"))
        self.assertTrue(any("is not the file of feed" in line for line in problems), problems)

    def test_sample_manifest_matches_the_real_folder(self):
        parsed = real_parsed()
        files = {"README.md": (), "answers.log": ()}
        for kind, name in (("work-status-both", "work-status-both.json"), ("work-status-spend", "work-status-spend.json"),
                           ("plan-view", "plan-view.json")):
            files[name] = parsed[kind]
        files.update({f"ticket-{number}.json": value for number, value in parsed["tickets"].items()})
        names = sorted(path.name for path in SAMPLE.iterdir())
        self.assertEqual(names, sorted(list(files) + ["reads.json"]))
        self.assertEqual(manifest_problems(parsed["reads"], files), [])


class SampleProblems(unittest.TestCase):
    def test_the_fixture_has_no_problem_and_the_count_is_the_number_of_reads(self):
        self.assertEqual(sample_problems(fx.reads(), fx.files()), ([], 4))

    def test_a_shape_problem_in_a_file_returns_only_shape_problems_prefixed_with_the_file_name(self):
        manifest, files = fx.reads(), fx.files()
        del files["plan-view.json"]["period"]
        files["extra.json"] = fx.plan()  # a manifest problem too: it must not show
        files["work-status-both.json"]["running"]["claude"] += 1  # a consistency problem too
        problems, count = sample_problems(manifest, files)
        self.assertIsNone(count)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("plan-view.json: period: missing key"), problems)

    def test_a_shape_problem_in_the_manifest_is_prefixed_with_reads_json(self):
        manifest = fx.reads()
        manifest["reads"][0]["exit"] = 4
        problems, count = sample_problems(manifest, fx.files())
        self.assertIsNone(count)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("reads.json: reads[0].exit:"), problems)

    def test_shape_problems_come_manifest_first_then_each_kind_in_the_command_order(self):
        manifest, files = fx.reads(), fx.files()
        manifest["reads"][0]["exit"] = 4
        del files["work-status-both.json"]["days"]
        del files["work-status-spend.json"]["days"]
        del files["plan-view.json"]["components"]
        problems, count = sample_problems(manifest, files)
        self.assertIsNone(count)
        self.assertEqual([line.split(":")[0] for line in problems],
                         ["reads.json", "work-status-both.json", "work-status-spend.json", "plan-view.json"])

    def test_without_shape_problems_the_lines_come_manifest_then_consistency_then_coverage(self):
        manifest, files = fx.reads(), fx.files()
        files["extra.json"] = fx.plan()
        files["work-status-both.json"]["running"]["claude"] += 1
        without_need(files_as_parsed(files), "release")
        problems, count = sample_problems(manifest, files)
        self.assertEqual(count, 4)
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(problems[0].startswith("extra.json: a sample file that no read"), problems)
        self.assertTrue(problems[1].startswith("running: running.claude"), problems)
        self.assertTrue(problems[2].startswith("coverage: case blocker-release"), problems)

    def test_a_file_that_is_not_json_is_a_manifest_problem_not_a_shape_problem(self):
        manifest, files = fx.reads(), fx.files()
        files["notes.txt"] = ()
        problems, count = sample_problems(manifest, files)
        self.assertEqual(count, 4)
        self.assertEqual(problems, ["notes.txt: unexpected file in the sample folder (only JSON files, README.md and answers.log)"])

    def test_a_kind_file_missing_from_the_files_is_a_shape_problem(self):
        files = fx.files()
        del files["plan-view.json"]
        problems, count = sample_problems(fx.reads(), files)
        self.assertIsNone(count)
        self.assertTrue(all(line.startswith("plan-view.json: ") for line in problems), problems)
        self.assertTrue(problems)

    def test_the_real_sample_has_no_problem(self):
        parsed = real_parsed()
        files = {"README.md": ()}
        for kind in ("work-status-both", "work-status-spend", "plan-view"):
            files[kind + ".json"] = parsed[kind]
        files.update({f"ticket-{number}.json": value for number, value in parsed["tickets"].items()})
        self.assertEqual(sample_problems(parsed["reads"], files), ([], 5))


def files_as_parsed(files):
    """The kind files of a `files` dict as `{kind: value}`, the same objects, for the `without_need` helper."""
    return {kind: files[kind + ".json"] for kind in ("work-status-both", "work-status-spend", "plan-view")}


if __name__ == "__main__":
    unittest.main()
