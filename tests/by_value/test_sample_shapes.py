"""The shape check of the sample files, by value on literals, and the real files against it."""

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import sample_fixtures as fx
from fell.core.shapes import parse_date, parse_time, plain_file_name, shape_problems

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
KINDS = ("work-status-both", "work-status-spend", "plan-view")


def holds(problems, *words):
    """True when one problem line holds every word."""
    return any(all(word in line for word in words) for line in problems)


class ShapeProblems(unittest.TestCase):
    def test_the_fixtures_have_their_shapes(self):
        self.assertEqual(shape_problems("work-status-both", fx.both()), [])
        self.assertEqual(shape_problems("work-status-spend", fx.spend()), [])
        self.assertEqual(shape_problems("plan-view", fx.plan()), [])
        self.assertEqual(shape_problems("reads", fx.reads()), [])

    def test_shape_problems_names_a_missing_key(self):
        value = fx.both()
        del value["needs"][0]["since"]
        del value["running"]["codex"]
        problems = shape_problems("work-status-both", value)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(holds(problems, "needs[0].since", "missing key"), problems)
        self.assertTrue(holds(problems, "running.codex", "missing key", "int"), problems)

    def test_for_owner_may_be_absent_and_is_a_bool_when_present(self):
        value = fx.both()
        del value["needs"][-1]["for_owner"]
        for good in (True, False, "absent"):
            with self.subTest(good=good):
                if good != "absent":
                    value["needs"][0]["for_owner"] = good
                else:
                    value["needs"][0].pop("for_owner", None)
                self.assertEqual(shape_problems("work-status-both", value), [])
        for wrong, found in (("false", "str"), (1, "int"), (None, "null")):
            with self.subTest(wrong=wrong):
                value["needs"][0]["for_owner"] = wrong
                problems = shape_problems("work-status-both", value)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(holds(problems, "needs[0].for_owner", "wanted bool", f"got {found}"), problems)

    def test_shape_problems_names_an_extra_key(self):
        value = fx.plan()
        value["period"]["goals"][0]["colour"] = "red"
        value["extra"] = 1
        problems = shape_problems("plan-view", value)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(holds(problems, "period.goals[0].colour", "extra key"), problems)
        self.assertTrue(holds(problems, "extra", "extra key"), problems)

    def test_shape_problems_names_a_wrong_kind(self):
        for wrong, found in ((True, "bool"), (1.5, "float"), (["x"], "list"), ("7", "str")):
            with self.subTest(found=found):
                value = fx.both()
                value["launches"][0]["minutes"] = wrong
                problems = shape_problems("work-status-both", value)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(holds(problems, "launches[0].minutes", "wanted int", f"got {found}"), problems)

    def test_shape_problems_names_a_list_where_an_object_is_wanted(self):
        value = fx.both()
        value["running"] = []
        problems = shape_problems("work-status-both", value)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(holds(problems, "running", "wanted object", "got list"), problems)

    def test_shape_problems_names_an_object_where_a_list_is_wanted(self):
        value = fx.both()
        value["needs"] = {}
        self.assertTrue(holds(shape_problems("work-status-both", value), "needs", "wanted list", "got object"))

    def test_shape_problems_names_a_bool_where_a_bool_is_wanted_as_something_else(self):
        value = fx.plan()
        value["period"]["day"]["ended"] = 0
        self.assertTrue(holds(shape_problems("plan-view", value), "period.day.ended", "wanted bool", "got int"))

    def test_shape_problems_names_a_bad_time(self):
        for text in ("2031-02-30T00:00:00Z", "2031-02-03T00:00:00+00:00", "2031-02-03t00:00:00z", "2031-02-03t00:00:00Z",
                     "2031-02-03T00:00:00z", "2031-02-03",
                     "2031-02-03T24:00:00Z", "2031-02-03T00:60:00Z", "2031-02-03T00:00:60Z", "2031-02-03 00:00:00Z",
                     "2031-02-29T00:00:00Z", "2031-13-01T00:00:00Z", "٢031-02-03T00:00:00Z"):
            with self.subTest(text=text):
                value = fx.both()
                value["read_at"] = text
                problems = shape_problems("work-status-both", value)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(holds(problems, "read_at", "TIME"), problems)

    def test_shape_problems_names_a_time_that_is_not_a_string(self):
        value = fx.both()
        value["read_at"] = 20310203
        self.assertTrue(holds(shape_problems("work-status-both", value), "read_at", "TIME", "got int"))

    def test_shape_problems_names_a_bad_date(self):
        for text in ("2031-02-30", "2031-02-03T00:00:00Z", "31-02-03", "2031-2-3", "2031/02/03"):
            with self.subTest(text=text):
                value = fx.plan()
                value["components"][0]["features"] = [{
                    **fx.block("F", "building", []), "id": "f", "added": text, "stale": False, "discussed": [],
                    "record": None, "deferred": [],
                }]
                problems = shape_problems("plan-view", value)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(holds(problems, "components[0].features[0].added", "DATE"), problems)

    def test_shape_problems_passes_a_real_leap_day_and_refuses_a_false_one(self):
        value = fx.plan()
        feature = {**fx.block("F", "building", []), "id": "f", "added": "2032-02-29", "stale": False,
                   "discussed": [], "record": None, "deferred": []}
        value["components"][0]["features"] = [feature]
        self.assertEqual(shape_problems("plan-view", value), [])
        feature["added"] = "2031-02-29"
        self.assertEqual(len(shape_problems("plan-view", value)), 1)

    def test_shape_problems_names_a_version_other_than_1(self):
        for wrong in (2, 0, True, 1.0, "1", None):
            with self.subTest(wrong=wrong):
                value = fx.plan()
                value["version"] = wrong
                problems = shape_problems("plan-view", value)
                self.assertEqual(len(problems), 1, problems)
                self.assertTrue(holds(problems, "version", "the int 1"), problems)

    def test_shape_problems_names_a_null_where_not_allowed(self):
        value = fx.both()
        value["repo"] = None
        value["launches"][0]["start"] = None
        value["needs"][0]["title"] = None
        problems = shape_problems("work-status-both", value)
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(holds(problems, "repo", "wanted str", "got null"), problems)
        self.assertTrue(holds(problems, "launches[0].start", "TIME", "got null"), problems)
        self.assertTrue(holds(problems, "needs[0].title", "wanted str", "got null"), problems)

    def test_shape_problems_passes_an_unknown_section(self):
        value = fx.both()
        value["needs"][0]["section"] = "a section nobody has named yet"
        value["launches"][0]["state"] = "a new state"
        plan = fx.plan()
        plan["period"]["goals"][0]["status"] = "a new status"
        plan["period"]["goals"][0]["tickets"][0]["state"] = "another new state"
        self.assertEqual(shape_problems("work-status-both", value), [])
        self.assertEqual(shape_problems("plan-view", plan), [])

    def test_shape_problems_passes_a_limit_line_and_a_pr_not_read(self):
        value = fx.both()
        self.assertIsNone(value["needs"][4]["number"])
        self.assertEqual(value["needs"][4]["section"], "not read in full")
        not_read = value["launches"][3]["prs"][1]
        self.assertEqual((not_read["state"], not_read["draft"], not_read["opened"]), (None, None, None))
        self.assertEqual(shape_problems("work-status-both", value), [])

    def test_shape_problems_refuses_a_null_number_on_a_launch_row(self):
        value = fx.both()
        value["launches"][0]["ticket"] = None
        self.assertTrue(holds(shape_problems("work-status-both", value), "launches[0].ticket", "wanted int", "got null"))

    def test_shape_problems_checks_the_spend_object_to_its_nineteen_keys(self):
        value = fx.spend()
        self.assertEqual(len(value["spend"]), 19)
        del value["spend"]["quota"]
        value["spend"]["rows"] = {}
        value["spend"]["bad_records"] = "0"
        value["spend"]["one_more"] = 1
        problems = shape_problems("work-status-spend", value)
        self.assertEqual(len(problems), 4, problems)
        self.assertTrue(holds(problems, "spend.quota", "missing key"), problems)
        self.assertTrue(holds(problems, "spend.rows", "wanted list", "got object"), problems)
        self.assertTrue(holds(problems, "spend.bad_records", "wanted int", "got str"), problems)
        self.assertTrue(holds(problems, "spend.one_more", "extra key"), problems)

    def test_shape_problems_passes_inner_spend_values_it_does_not_check(self):
        value = fx.spend()
        value["spend"]["rows"] = [1, "two", None, {"x": 1.5}]
        value["spend"]["weights"] = {"anything": [True]}
        self.assertEqual(shape_problems("work-status-spend", value), [])

    def test_shape_problems_checks_the_manifest(self):
        value = fx.reads()
        value["reads"][0]["exit"] = 4
        value["reads"][1]["feed"] = "spend"
        value["reads"][2]["exit"] = True
        problems = shape_problems("reads", value)
        self.assertEqual(len(problems), 3, problems)
        self.assertTrue(holds(problems, "reads[0].exit", "one of 0, 1, 2, 3"), problems)
        self.assertTrue(holds(problems, "reads[1].feed", "one of"), problems)
        self.assertTrue(holds(problems, "reads[2].exit", "one of 0, 1, 2, 3", "bool"), problems)

    def test_shape_problems_refuses_the_old_source_key_of_a_read_by_name(self):
        value = fx.reads()
        value["reads"][0]["source"] = value["reads"][0].pop("feed")
        problems = shape_problems("reads", value)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(holds(problems, "reads[0].feed", "missing key"), problems)
        self.assertTrue(holds(problems, "reads[0].source", "extra key"), problems)

    def test_shape_problems_makes_an_unknown_kind_one_problem(self):
        for kind in ("nonsense", "", None, ["plan-view"]):
            with self.subTest(kind=kind):
                problems = shape_problems(kind, {})
                self.assertEqual(len(problems), 1, problems)
                self.assertIn("unknown shape kind", problems[0])

    def test_shape_problems_names_a_top_level_value_that_is_not_an_object(self):
        problems = shape_problems("plan-view", [])
        self.assertEqual(problems, ["(top): wanted object, got list"])

    def test_every_sample_file_matches_its_shape(self):
        for kind in KINDS + ("reads",):
            with self.subTest(kind=kind):
                value = json.loads((SAMPLE / (kind + ".json" if kind != "reads" else "reads.json")).read_text(encoding="utf-8"))
                self.assertEqual(shape_problems(kind, value), [])


class Times(unittest.TestCase):
    def test_parse_time_matches_the_calendar_for_real_times(self):
        for text in ("1970-01-01T00:00:00Z", "1999-12-31T23:59:59Z", "2000-02-29T12:00:00Z", "2000-03-01T00:00:00Z",
                     "2031-03-05T12:00:00Z", "2031-12-31T23:59:59Z", "2032-02-29T06:07:08Z", "2100-02-28T00:00:00Z",
                     "2100-03-01T00:00:00Z", "1969-12-31T23:59:59Z", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"):
            with self.subTest(text=text):
                expected = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                self.assertEqual(parse_time(text), int(expected.timestamp()))

    def test_parse_time_refuses_what_is_not_exactly_a_time(self):
        for text in ("2100-02-29T00:00:00Z", "2031-02-03T00:00:00", "2031-02-03T00:00:00.5Z", " 2031-02-03T00:00:00Z",
                     "2031-02-03T0:00:00Z", "", None, 5, "0000-01-01T00:00:00Z"):
            with self.subTest(text=text):
                self.assertIsNone(parse_time(text))

    def test_parse_date(self):
        self.assertEqual(parse_date("2032-02-29"), (2032, 2, 29))
        self.assertIsNone(parse_date("2031-02-29"))
        self.assertIsNone(parse_date("2031-04-31"))
        self.assertIsNone(parse_date("2031-00-10"))
        self.assertIsNone(parse_date(20310203))

    def test_plain_file_name_refuses_a_name_that_could_leave_the_folder(self):
        for name in ("plan-view.json", "a_b.c-d.json", "A1.json"):
            self.assertTrue(plain_file_name(name), name)
        for name in ("../x.json", "a/b.json", "/etc/x.json", ".hidden.json", "a..b.json", "x.txt", "x", "", None, "a b.json", "x\n.json"):
            self.assertFalse(plain_file_name(name), name)


if __name__ == "__main__":
    unittest.main()
