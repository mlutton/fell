"""Ticket shapes and consistency in copies of the sample values."""

import unittest
from pathlib import Path

from fell.core.sample_check import sample_problems
from fell.core.shapes import shape_problems
from fell.shell.sample import load_folder

SAMPLE = Path(__file__).resolve().parents[2] / "sample"


class TicketSample(unittest.TestCase):
    def test_sample_ticket_shapes(self):
        files, _ = load_folder(SAMPLE)
        for name in ("ticket-5011.json", "ticket-5012.json", "ticket-5033.json"):
            with self.subTest(name=name):
                self.assertEqual(shape_problems("ticket-view", files[name]), [])

    def test_shape_refusals_name_the_path(self):
        cases = (
            ("missing", lambda value: value["scope"].pop("body"), "scope.body: missing key"),
            ("extra", lambda value: value["ticket"].update(extra=True), "ticket.extra: extra key"),
            ("boolean", lambda value: value.update(number=True), "number: wanted int, got bool"),
            ("offset", lambda value: value["newest"].update(created="2031-03-05T09:00:00+00:00"),
             "newest.created: wanted TIME"),
            ("null", lambda value: value["question"].update(body=None), "question.body: wanted str, got null"),
        )
        for name, change, expected in cases:
            with self.subTest(name=name):
                files, _ = load_folder(SAMPLE)
                value = files["ticket-5012.json"]
                change(value)
                problems = shape_problems("ticket-view", value)
                self.assertEqual(len(problems), 1)
                self.assertTrue(problems[0].startswith(expected), problems)

    def test_relation_titles_are_required(self):
        for section in ("blocked_by", "blocks"):
            with self.subTest(section=section):
                files, _ = load_folder(SAMPLE)
                value = files["ticket-5011.json"]
                value["ticket"][section][0].pop("title", None)
                self.assertEqual(
                    shape_problems("ticket-view", value),
                    [f"ticket.{section}[0].title: missing key (wanted str)"],
                )

    def test_ticket_shape_and_cross_file_refusals_name_the_file_and_field(self):
        cases = (
            ("extra", "ticket-5012.json", lambda files: files["ticket-5012.json"].update(extra=True), "extra"),
            ("number", "ticket-5013.json", lambda files: files.update(
                {"ticket-5013.json": dict(files["ticket-5012.json"], number=5014)}), "number"),
            ("title", "ticket-5012.json", lambda files: files["ticket-5012.json"]["ticket"].update(
                title="Another sample title"), "ticket.title"),
            ("since", "ticket-5012.json", lambda files: files["ticket-5012.json"]["question"].update(
                created="2031-03-04T16:31:00Z"), "question.created"),
            ("missing question", "ticket-5012.json", lambda files: files["ticket-5012.json"].update(question=None),
             "question"),
            ("unreachable file", "ticket-05012.json", lambda files: files.update(
                {"ticket-05012.json": files.pop("ticket-5012.json")}), "number"),
        )
        for name, filename, change, path in cases:
            with self.subTest(name=name):
                files, manifest = load_folder(SAMPLE)
                change(files)
                problems, _ = sample_problems(manifest, files)
                self.assertTrue(any(line.startswith(f"{filename}: {path}:") for line in problems), problems)

    def test_future_ticket_cannot_cover_an_open_question(self):
        files, manifest = load_folder(SAMPLE)
        files["ticket-5012.json"]["read_at"] = "2031-03-05T12:00:01Z"
        self.assertEqual(sample_problems(manifest, files), ([
            "ticket-5012.json: dated after now",
            "coverage: case ticket-open-question is not shown by the sample",
        ], 5))

    def test_removing_question_ticket_names_open_question_case(self):
        self.assert_missing_case("ticket-5012.json", "ticket-open-question")

    def test_removing_scope_ticket_names_scope_with_pull_case(self):
        self.assert_missing_case("ticket-5011.json", "ticket-scope-with-pull")

    def test_removing_empty_ticket_names_nothing_written_case(self):
        self.assert_missing_case("ticket-5033.json", "ticket-nothing-written")

    def assert_missing_case(self, filename, case):
        files, manifest = load_folder(SAMPLE)
        del files[filename]
        self.assertEqual(sample_problems(manifest, files), ([f"coverage: case {case} is not shown by the sample"], 5))
