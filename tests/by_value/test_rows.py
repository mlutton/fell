"""How a row is worded, by table, then on the pages through the Flask test client."""

import json
import re
import unittest
from pathlib import Path

from fell.core.rows import (
    comment_heading, other_repository, pull_state, row_parts, since_text, text_below_heading,
)
from fell.core.screens import wait_text
from fell.core.shapes import KIND_BOTH, KIND_PLAN, parse_time
from fell.shell import app

ROOT = Path(__file__).resolve().parents[2]
REPO = "sample-org/sample-home"
HOME = f"https://github.com/{REPO}"
COMMAND = "scripts/start-builder --release --model sample-model-x 5017"
READ_AT = "2031-03-05T11:58:30Z"
NOW = parse_time("2031-03-05T12:00:00Z")
HOST = {"Host": "localhost:8420"}


def item(kind, lines, number=5017, ticket=5017, prs=()):
    return {
        "kind": kind, "number": number, "lines": lines, "prs": list(prs),
        "ticket_url": None if ticket is None else f"{HOME}/issues/{ticket}",
    }


class Words(unittest.TestCase):
    def test_a_wait_is_in_days_from_48_hours_on(self):
        for seconds, expected in (
            (0, "under 1 min"), (70200, "19 h 30 min"), (172799, "47 h 59 min"), (172800, "2 days"),
            (259199, "2 days"), (259200, "3 days"), (1982820, "22 days"),
        ):
            with self.subTest(seconds=seconds):
                self.assertEqual(wait_text(seconds), expected)

    def test_since_leaves_out_what_the_read_already_says(self):
        for since, expected in (
            ("2031-03-05T07:30:00Z", "07:30"), ("2031-03-04T16:30:00Z", "4 Mar, 16:30"),
            ("2030-12-31T23:59:00Z", "31 Dec 2030, 23:59"),
        ):
            with self.subTest(since=since):
                self.assertEqual(since_text(since, READ_AT), expected)

    def test_a_pull_request_state_and_repository(self):
        self.assertEqual([pull_state(s) for s in ("MERGED", "open", None)], ["merged", "open", "not read"])
        self.assertEqual(other_repository(REPO, REPO), None)
        self.assertEqual(other_repository("sample-org/sample-public", REPO), "sample-public")

    def test_a_heading_the_text_begins_with_is_left_out(self):
        for heading, body, expected in (
            ("## Scope", "## Scope\n\nText", None), ("One line.", "One line.", None), (None, "Text", None),
            ("## Scope", "\n## Scope\nText", None), ("Body", "Text", "Body"),
            ("Body", "Body parts are listed.", "Body"),
        ):
            with self.subTest(heading=heading, body=body):
                self.assertEqual(comment_heading({"heading": heading, "body": body}), expected)


    def test_the_text_below_a_heading_does_not_repeat_it(self):
        for heading, body, expected in (
            ("## Q", "## Q\n\nWhich?\nThis?", "Which?\nThis?"), ("## Q", "## Q", ""), ("## Q", " Which?", " Which?"),
            (None, "Which?", "Which?"),
        ):
            with self.subTest(heading=heading, body=body):
                self.assertEqual(text_below_heading({"heading": heading, "body": body}), expected)


class RowParts(unittest.TestCase):
    def parts(self, *args, **more):
        parts = row_parts(item(*args, **more), REPO)
        return parts["command"], parts["text"], parts["sentence"], parts["action"]

    def test_the_lines_of_a_row(self):
        note = "note: an answer is newer than the scope"
        pull = f"{HOME}/pull/5044"
        for name, row, expected in (
            ("a command", item("release", [COMMAND]), (COMMAND, None, True, None)),
            ("a command that names the ticket by address", item("release", [f"{COMMAND} {HOME}/issues/5017"]),
             (f"{COMMAND} {HOME}/issues/5017", None, True, None)),
            ("a command, then a note", item("release", [COMMAND, note]), (COMMAND, note, True, None)),
            ("both on one line", item("release", [f"{COMMAND}; {note}"]), (COMMAND, note, True, None)),
            ("words, then a command", item("release", ["written", COMMAND]), (COMMAND, "written", True, None)),
            ("a release with no command", item("release", ["written; waiting"]), (None, "written; waiting", True, None)),
            ("a command elsewhere is text", item("build ended, still open", [COMMAND]), (None, COMMAND, False, None)),
            ("the ticket's own address", item("labelled for a person", [f"{HOME}/issues/5017"]), (None, None, True, None)),
            ("a comment to answer", item("answer a question", [f"{HOME}/issues/5017#issuecomment-1"]),
             (None, None, True, "answer")),
            ("a comment with no button to it", item("shaped, waiting", [f"{HOME}/issues/5017#issuecomment-1"]),
             (None, f"{HOME}/issues/5017#issuecomment-1", False, None)),
            ("another ticket's address", item("release", [f"{HOME}/issues/50171"]),
             (None, f"{HOME}/issues/50171", False, None)),
            ("a pull request with no ticket",
             item("pull request, not checked", [f"{pull} (review section: none in body)", "no ticket read for it"], 5044, None),
             (None, "review section: none in body; no ticket read for it", True, "open")),
        ):
            with self.subTest(name):
                parts = row_parts(row, REPO)
                self.assertEqual(tuple(parts[key] for key in ("command", "text", "sentence", "action")), expected)

    def test_a_line_with_any_other_character_is_never_a_command_to_copy(self):
        for extra in ("&& rm x", "| sh", "$(id)", "`id`", "> x", "'x'", "\nid", "\u2013release", ";id", "~", "*"):
            with self.subTest(extra=extra):
                line = f"{COMMAND} {extra}"
                self.assertEqual(self.parts("release", [line])[:2], (None, line))

    def test_a_pull_request_row_goes_to_the_address_read_or_else_to_the_one_of_its_number(self):
        read = {"number": 5041, "url": "https://example.com/x/pull/5041"}
        for prs, repo, expected in (
            ([read], REPO, read["url"]), ([], REPO, f"{HOME}/pull/5041"), ([], "bad", None), ([{**read, "url": None}], REPO, None),
        ):
            with self.subTest(prs=prs, repo=repo):
                parts = row_parts(item("merge a pull request", [], 5041, None, prs), repo)
                self.assertEqual((parts["pull_url"], parts["action"]), (expected, "merge" if expected else None))


    def test_a_row_that_offers_no_action_keeps_every_line_the_action_would_carry(self):
        for kind, line in (("release", COMMAND), ("answer a question", f"{HOME}/issues/5017#issuecomment-1")):
            with self.subTest(kind=kind):
                parts = row_parts(item(kind, [line]), REPO, acts=False)
                self.assertEqual((parts["command"], parts["text"], parts["action"]), (None, line, None))

    def test_a_pull_request_row_takes_the_address_its_line_begins_with(self):
        other = "https://github.com/sample-org/sample-public/pull/5044"
        for line, expected in (
            (f"{other} (check passed)", other), (f"{other}1 (check passed)", f"{HOME}/pull/5044"),
            ("https://evil.example/a/b/pull/5044", f"{HOME}/pull/5044"), ("no address", f"{HOME}/pull/5044"),
        ):
            with self.subTest(line=line):
                self.assertEqual(row_parts(item("merge a pull request", [line], 5044, None), REPO)["pull_url"], expected)


class Pages(unittest.TestCase):
    def page(self, path, change=lambda both, ticket: None):
        """The page over the sample's work and plan reads and one ticket, after `change` edited two of them."""
        both, plan, ticket = (json.loads((ROOT / "sample" / name).read_text(encoding="utf-8"))
                              for name in ("work-status-both.json", "plan-view.json", "ticket-5012.json"))
        change(both, ticket)
        reads = [(KIND_BOTH, both["read_at"], 3, both), (KIND_PLAN, plan["read_at"], 0, plan)]
        client = app.create_app(8420, app.Kept(reads), lambda: NOW, read_ticket=lambda number: (0, ticket)).test_client()
        response = client.get(path, headers=HOST)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def row(self, page, number):
        return next(row for row in page.split('<li class="need">')[1:] if f'class="num">{number}<' in row)

    def test_now_offers_one_action_a_row(self):
        page = self.page("/now")
        self.assertIn('<a class="btn" href="/ticket/5012">Read and answer</a>', self.row(page, "5012"))
        self.assertIn(f"<code>{COMMAND}</code>", self.row(page, "5017"))
        self.assertIn("Merge on GitHub ↗</a>", self.row(page, "PR 5041"))
        self.assertNotIn('class="do"', self.row(page, "5021"))

    def test_now_has_the_copy_script_only_with_a_command(self):
        def no_command(both, ticket):
            both["needs"][2]["lines"] = ["written"]

        self.assertEqual(self.page("/now").count("<script"), 1)
        page = self.page("/now", no_command)
        self.assertNotIn("<script", page)
        self.assertNotIn("data-copy", page)

    def test_now_links_a_pull_request_that_no_ticket_was_found_for(self):
        def unmatched(both, ticket):
            for launch in both["launches"]:
                launch["prs"] = []

        row = self.row(self.page("/now", unmatched), "PR 5041")
        self.assertEqual(row.count(f'href="{HOME}/pull/5041"'), 2)
        self.assertIn("No ticket found", row)
        self.assertNotIn("No pull request", row)

    def test_now_and_work_name_the_repository_of_a_pull_request_elsewhere(self):
        def elsewhere(both, ticket):
            pull = both["launches"][0]["prs"][0]
            pull["state"] = "MERGED"
            both["launches"][0]["prs"].append({**pull, "number": 5042, "repository": "sample-org/sample-public", "state": None})

        text = {path: re.sub(r"<[^>]+>", " ", self.page(path, elsewhere)) for path in ("/now", "/work")}
        self.assertRegex(text["/now"], r"PR 5041 ↗\s+merged\s")
        for page in text.values():
            self.assertNotIn("MERGED", page)
        self.assertRegex(text["/work"], r"PR 5041 ↗\s+merged\s+PR 5042 ↗\s+not read\s+sample-public")

    def test_a_long_wait_is_in_days_on_every_page(self):
        def long_ago(both, ticket):
            both["needs"][0]["since"] = ticket["question"]["created"] = "2031-02-10T13:10:00Z"

        for path in ("/now", "/work", "/ticket/5012"):
            with self.subTest(path=path):
                page = self.page(path, long_ago)
                self.assertIn("22 days", page)
                self.assertNotIn("550 h", page)
        self.assertIn("since 10 Feb, 13:10", self.page("/now", long_ago))

    def test_a_ticket_says_each_thing_once(self):
        def same_heading(both, ticket):
            ticket["newest"].update(heading="Parked until shaped.", body="Parked until shaped.")
            ticket["scope"].update(heading="## Scope (current)", body="## Scope (current)\n\nText")

        page = self.page("/ticket/5012", same_heading)
        self.assertEqual((page.count("Parked until shaped."), page.count("## Scope (current)")), (1, 1))
        self.assertEqual(page.count('class="read '), 1)
        self.assertIn('<a href="/work">Work</a> / Seed catalogue (lane A)</p>', page)

    def test_a_ticket_shows_the_newest_comment_once_when_it_is_the_question_or_the_scope(self):
        for section, words in (("question", "The newest comment is the question above."),
                               ("scope", "The newest comment is the current scope.")):
            def same(both, ticket):
                ticket[section].update(heading="## Heading", body="## Heading\n\nOnly once.")
                ticket["newest"].update({key: ticket[section][key] for key in ("heading", "url", "body")})

            with self.subTest(section=section):
                page = self.page("/ticket/5012", same)
                self.assertEqual((page.count("## Heading"), page.count("Only once.")), (1, 1))
                self.assertIn(words, page)

    def test_a_failed_ticket_read_leaves_the_other_read_lines_out_of_the_band(self):
        """Unchanged behaviour, pinned: the read lines share one element only after a good ticket read."""
        both, plan = (json.loads((ROOT / "sample" / name).read_text(encoding="utf-8"))
                      for name in ("work-status-both.json", "plan-view.json"))
        kept = app.Kept([(KIND_BOTH, both["read_at"], 3, both), (KIND_PLAN, plan["read_at"], 0, plan)])
        client = app.create_app(8420, kept, lambda: NOW, read_ticket=lambda number: (1, None)).test_client()
        page = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        band = page.split('class="read failed"')[1].split("</div>")[0]
        self.assertIn("Ticket: the read at", band)
        self.assertNotIn("Work", band)
        self.assertRegex(page, r'<div class="read">\s*<span>.*Plan')


if __name__ == "__main__":
    unittest.main()
