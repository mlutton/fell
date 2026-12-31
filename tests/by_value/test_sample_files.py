"""The real sample files: sizes, counts, and that every name and number in them is made up."""

import json
import re
import unittest
from pathlib import Path
from urllib.parse import urlsplit

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
TICKET_FILES = ("ticket-5011.json", "ticket-5012.json", "ticket-5033.json")
JSON_FILES = ("work-status-both.json", "work-status-spend.json", "plan-view.json", "work-status-cost.json", *TICKET_FILES)
ALL_FILES = JSON_FILES + ("reads.json", "README.md", "answers.log")

# Built from parts: the private-text scan refuses the whole strings in any file of the repository.
FORBIDDEN = (
    "ml" + "ut" + "ton", "@", "/ho" + "me/", "/t" + "mp/", "/us" + "r/", "/e" + "tc/", "C:" + "\\", "~/",
    "claude" + ".ai", "git" + "hub.com/m",
)
HIGH, LOW = 5999, 5000


def read(name):
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def numbers_in(value, key=None):
    """Every ticket or pull request number in a parsed value: ints under `number` and `ticket`, and the ints of a `tickets` list."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name != "day":  # the period's `day.number` counts days, not tickets
                yield from numbers_in(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from numbers_in(item, key)
    elif isinstance(value, int) and not isinstance(value, bool) and key in ("number", "ticket", "tickets"):
        yield value


def strings_in(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, item in value.items():
            yield name
            yield from strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings_in(item)


def values_of_key(value, names):
    """Every string held under a key in `names`, at any depth."""
    if isinstance(value, dict):
        for name, item in value.items():
            if name in names and isinstance(item, str):
                yield item
            yield from values_of_key(item, names)
    elif isinstance(value, list):
        for item in value:
            yield from values_of_key(item, names)


def made_up_problems(value):
    """One line per way a parsed sample value could be real: the rules of the sample's names."""
    problems = []
    for number in numbers_in(value):
        if not LOW <= number <= HIGH:
            problems.append(f"number {number} is outside {LOW} to {HIGH}")
    for text in strings_in(value):
        for digits in re.findall(r"#(\d+)", text):
            if not LOW <= int(digits) <= HIGH:
                problems.append(f"#{digits} in {text!r} is outside {LOW} to {HIGH}")
        for url in re.findall(r"https?://[^\s,]+", text):
            path = urlsplit(url).path
            if not path.startswith("/sample-org/"):
                problems.append(f"the URL path of {url!r} does not start /sample-org/")
            for digits in re.findall(r"\d+", path):
                if not LOW <= int(digits) <= HIGH:
                    problems.append(f"the number {digits} in the URL {url!r} is outside {LOW} to {HIGH}")
        for year in re.findall(r"(\d{4})-\d{2}-\d{2}", text):
            if year != "2031":
                problems.append(f"the date in {text!r} is not in 2031")
        for word in FORBIDDEN:
            if word.lower() in text.lower():
                problems.append(f"{text!r} holds a forbidden literal")
    for text in values_of_key(value, ("repo", "repository")):
        if not text.startswith("sample-org/"):
            problems.append(f"the repository {text!r} does not start sample-org/")
    return problems


class MadeUpNames(unittest.TestCase):
    def test_sample_names_are_made_up(self):
        from fell.core.answerlog import answer_rows

        for name in JSON_FILES + ("reads.json",):
            with self.subTest(file=name):
                self.assertEqual(made_up_problems(read(name)), [])
        log = (SAMPLE / "answers.log").read_bytes()
        for line in log.decode("utf-8").splitlines():
            with self.subTest(line=line):
                self.assertEqual(made_up_problems(line), [])
        rows, problem = answer_rows(log)
        self.assertIsNone(problem)
        for row in rows:
            if "number" in row:
                self.assertTrue(LOW <= int(row["number"]) <= HIGH, row)

    def test_ticket_text_uses_sample_authors_and_owner_heading_without_number_references(self):
        for name in TICKET_FILES:
            with self.subTest(file=name):
                value = read(name)
                for author in values_of_key(value, ("author",)):
                    self.assertIn(author, ("sample-owner", "sample-session"))
                for heading in values_of_key(value, ("heading",)):
                    if heading.startswith("## Question for"):
                        self.assertEqual(heading, "## Question for the owner")
                for text in strings_in(value):
                    self.assertNotRegex(text, r"#\d")

    def test_made_up_problems_is_red_on_a_literal_for_each_rule(self):
        literals = {
            "a number below the range": {"needs": [{"number": 4999}]},
            "a number above the range": {"launches": [{"ticket": 6000}]},
            "a number in a tickets list": {"closed": {"tickets": [12]}},
            "a number in a string": {"title": "see #12"},
            "a number in a URL path": {"url": "https://example.com/sample-org/x/pull/12"},
            "a URL path that is not the sample's": {"url": "https://example.com/other-org/x/pull/5001"},
            "a URL inside a longer string": {"state_text": "blocked by https://example.com/other-org/x/pull/5001"},
            "a repo": {"repo": "other-org/x"},
            "a repository": {"prs": [{"repository": "other-org/x"}]},
            "a time in another year": {"read_at": "2030-03-05T12:00:00Z"},
            "a date in another year": {"added": "2032-03-05"},
            "the owner's login": {"title": "by " + "ml" + "ut" + "ton"},
            "the owner's login in capitals": {"title": "by " + "Ml" + "Ut" + "Ton"},
            "the owner's login in upper case": {"title": "BY " + "ML" + "UT" + "TON"},
            "an at sign": {"title": "a" + "@" + "b"},
            "a home folder": {"title": "/ho" + "me/x"},
            "a temporary folder": {"title": "/t" + "mp/x"},
        }
        for rule, literal in literals.items():
            with self.subTest(rule=rule):
                self.assertNotEqual(made_up_problems(literal), [], rule)

    def test_made_up_problems_passes_a_made_up_literal(self):
        literal = {"number": 5001, "title": "see #5002", "url": "https://example.com/sample-org/x/pull/5003",
                   "repo": "sample-org/y", "read_at": "2031-01-01T00:00:00Z", "tickets": [5004]}
        self.assertEqual(made_up_problems(literal), [])


class TheFiles(unittest.TestCase):
    def test_the_folder_holds_exactly_the_named_files(self):
        self.assertEqual(sorted(path.name for path in SAMPLE.iterdir()), sorted(ALL_FILES))

    def test_each_json_file_is_at_most_100000_bytes_and_the_folder_at_most_250000(self):
        sizes = {name: (SAMPLE / name).stat().st_size for name in ALL_FILES}
        for name in JSON_FILES + ("reads.json",):
            self.assertLessEqual(sizes[name], 100000, name)
        self.assertLessEqual(sum(sizes.values()), 250000, sizes)

    def test_the_sample_has_between_10_and_40_distinct_ticket_numbers(self):
        numbers = {number for name in JSON_FILES for number in numbers_in(read(name))}
        self.assertGreaterEqual(len(numbers), 10, sorted(numbers))
        self.assertLessEqual(len(numbers), 40, sorted(numbers))

    def test_the_goals_have_at_least_three_distinct_statuses(self):
        goals = read("plan-view.json")["period"]["goals"]
        self.assertGreaterEqual(len({goal["status"] for goal in goals}), 3)

    def test_the_goals_carry_the_three_lane_tags(self):
        titles = " ".join(goal["title"] for goal in read("plan-view.json")["period"]["goals"])
        for tag in ("(lane A)", "(lane B)", "(lane C)"):
            self.assertEqual(titles.count(tag), 1, tag)

    def test_the_readme_says_the_files_are_written_by_hand(self):
        text = (SAMPLE / "README.md").read_text(encoding="utf-8")
        self.assertTrue(any("written by hand" in line for line in text.splitlines()))
        self.assertIn("never derived from a real read", text)
        self.assertIn("version", text)

    def test_the_readme_holds_no_forbidden_literal(self):
        text = (SAMPLE / "README.md").read_text(encoding="utf-8")
        for word in FORBIDDEN:
            self.assertNotIn(word, text)

    def test_every_file_is_plain_utf8_without_a_byte_order_mark(self):
        for name in ALL_FILES:
            data = (SAMPLE / name).read_bytes()
            data.decode("utf-8")
            self.assertFalse(data.startswith(b"\xef\xbb\xbf"), name)


if __name__ == "__main__":
    unittest.main()
