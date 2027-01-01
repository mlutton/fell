"""Tests of the two pages (`fell.shell.app`): what Now and Work show for the real sample at its own
`now`, for variants of it made in a temporary folder, and for hostile strings; and the assets.

The sample's own `now` is `2031-03-05T12:00:00Z`. A variant copies the sample folder and changes
parsed files before it writes them back, so each case names what is different. The pages are read
through the Flask test client with a good `Host` header, and through `main` for the command line.
"""

import base64
import copy
import hashlib
import io
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from compiled_templates import sharing
from fell.shell import app as shell_app
from fell.shell.app import Kept, create_app, main
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"
DESIGN = ROOT / "design"
PORT = 8420
GOOD = {"Host": f"localhost:{PORT}"}
FONT_SHA256 = "8c2def024c1bf31aacf3624ae3c4d701269b4ec3dc765c04830839f0d36b2d9e"


def read_sample(name):
    return json.loads((SAMPLE / name).read_text(encoding="utf-8"))


def read_at(manifest, feed, at):
    """The index of the manifest's read of `feed` made at `at`."""
    return next(i for i, read in enumerate(manifest["reads"]) if read["feed"] == feed and read["at"] == at)


class Variants(unittest.TestCase):
    """A base for tests that change the sample: `folder(change)` copies it and applies `change`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.count = 0
        self.apps = {}

    def folder(self, change=None):
        """A copy of the sample folder; `change(manifest, both, plan)` edits the three parsed files."""
        self.count += 1
        target = Path(self.tmp.name) / f"sample-{self.count}"
        shutil.copytree(SAMPLE, target)
        manifest, both, plan = (read_sample(n) for n in ("reads.json", "work-status-both.json", "plan-view.json"))
        if change is not None:
            change(manifest, both, plan)
        for name, value in (("reads.json", manifest), ("work-status-both.json", both), ("plan-view.json", plan)):
            (target / name).write_text(json.dumps(value), encoding="utf-8")
        return target

    def client(self, folder=None):
        """A fresh client for the app serving this test's fixed sample snapshot."""
        folder = folder or SAMPLE
        if folder not in self.apps:
            env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(folder)}
            reads, now = shell_app._read_sample(env)
            self.apps[folder] = sharing(create_app(PORT, Kept(reads), lambda: now))
        return self.apps[folder].test_client()

    def get(self, name, folder=None):
        response = self.client(folder).get(f"/{name}", headers=GOOD)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)


def text_of(page):
    """The page's text with the tags removed and white space collapsed."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page))


class TheRealSample(Variants):
    def test_ticket_links_follow_the_order_of_now_items_and_work_rows(self):
        for page, expected in (
            ("now", ["5012", "5012", "5017", "5011", "5021", "5013"]),
            ("work", ["5011", "5012", "5013", "5016", "5017", "5018", "5021", "5022", "5048"]),
        ):
            with self.subTest(page=page):
                self.assertEqual(re.findall(r'href="/ticket/(\d+)"', self.get(page)), expected)

    def test_ticket_links_use_numbers_the_ticket_route_accepts(self):
        for number in (0, -1, 1000000):
            with self.subTest(number=number):
                def change(manifest, both, plan):
                    for launch in both["launches"]:
                        if launch["ticket"] == 5011:
                            launch["ticket"] = number

                folder = self.folder(change)
                for screen in ("now", "work"):
                    page = self.get(screen, folder)
                    self.assertIn('href="/ticket/5012"', page)
                    self.assertNotIn(f'href="/ticket/{number}"', page)

    def test_now_shows_the_four_needs_longest_wait_first(self):
        page = self.get("now")
        text = text_of(page)
        self.assertIn("4 things need you", text)
        self.assertIn("Longest wait first.", text)
        numbers = re.findall(r'<span class="num">([^<]*)</span>', page)
        self.assertEqual(numbers, ["5012", "5017", "PR 5041", "5021", "5013"])
        for words in ("19 h 30 min", "4 h", "2 h 50 min", "No time given", "In part:", "sample-org/sample-extras was not read",
                      "not read in full", "a few items were not listed"):
            self.assertIn(words, text)
        self.assertIn('aria-label="4 waiting">4<', page)
        self.assertRegex(page, r'href="[^"]*/issues/5011"')
        self.assertRegex(page, r'href="[^"]*/pull/5041"')
        self.assertIn("Home checkout not read", text)

    def test_the_wait_bars_are_the_waits_over_the_longest(self):
        page = self.get("now")
        self.assertEqual(re.findall(r'<i style="width: (\d+)%">', page), ["100", "21", "15"])

    def test_work_shows_the_sessions_the_lanes_and_one_row_of_a_running_builder(self):
        page = self.get("work")
        text = text_of(page)
        for words in ("4 sessions are running", "2 claude, 1 codex, 1 unknown", "8 tickets open in 3 lanes",
                      "Seed catalogue (lane A)", "Shelf labels (lane B)", "Greenhouse log (lane C)",
                      "builder, running", "claude-sample-1 2 h 30 min"):
            self.assertIn(words, text)
        self.assertNotIn("Garden map redraw", text)

    def test_the_failed_plan_read_shows_the_lanes_from_its_good_read(self):
        text = text_of(self.get("work"))
        self.assertIn("Plan: the read at 11:57 failed.", text)
        self.assertIn("Showing the read from 11:50, 10 min ago.", text)
        self.assertNotIn("Not in a lane", text)

    def test_the_pages_say_only_what_the_design_says_in_the_words_it_shares(self):
        shared = {
            "now.html": ("Longest wait first.", "No time given"),
            "work.html": ("Plan state", "Waits on you", "Pull requests", "Showing the read from", "was not read"),
            "now-empty.html": ("Nothing needs you",),
            "work-empty.html": ("No sessions are running",),
            "now-stale.html": ("needed you at",),
            "work-stale.html": ("were running at",),
        }
        pages = {"now": text_of(self.get("now")), "work": text_of(self.get("work"))}
        for design, words in shared.items():
            design_text = (DESIGN / "screens" / design).read_text(encoding="utf-8")
            for word in words:
                self.assertIn(word, design_text, (design, word))
        for word in shared["now.html"]:
            self.assertIn(word, pages["now"])
        for word in shared["work.html"][:4]:
            self.assertIn(word, pages["work"])
        self.assertIn("was not read", pages["work"])

    def test_the_root_redirects_to_now(self):
        response = self.client().get("/", headers=GOOD)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/now")

    def test_two_runs_of_a_sample_page_are_the_same(self):
        self.assertEqual(self.get("now"), self.get("now"))
        self.assertEqual(self.get("work"), self.get("work"))


class VariantsOfNow(Variants):
    def test_unmatched_pull_request_title_has_no_ticket_link(self):
        def unmatch_pull(manifest, both, plan):
            for launch in both["launches"]:
                launch["prs"] = []

        page = self.get("now", self.folder(unmatch_pull))
        self.assertRegex(page, r'<h2>Import the seed list from a spreadsheet\s+<span class="num">PR 5041</span>')
        self.assertEqual(re.findall(r'href="/ticket/(\d+)"', page), ["5012", "5012", "5017", "5021", "5013"])

    def clear_needs(self, manifest, both, plan):
        both["needs"] = []
        both["not_read"] = []
        both["not_listed"] = ""

    def test_nothing_needs_you_only_after_a_good_complete_read(self):
        page = self.get("now", self.folder(self.clear_needs))
        text = text_of(page)
        self.assertIn("Nothing needs you", text)
        self.assertNotIn('class="count"', page)

    def test_a_read_that_left_something_out_does_not_say_nothing_needs_you(self):
        def partial(manifest, both, plan):
            self.clear_needs(manifest, both, plan)
            both["not_read"] = ["sample-org/sample-extras"]

        text = text_of(self.get("now", self.folder(partial)))
        self.assertNotIn("Nothing needs you", text)
        self.assertIn("Nothing is listed as needing you.", text)
        self.assertIn("sample-org/sample-extras was not read", text)

    def test_a_stale_read_puts_the_heading_in_the_past(self):
        def stale(manifest, both, plan):
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:50:00Z")]["at"] = "2031-03-05T11:30:00Z"
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:58:30Z")]["at"] = "2031-03-05T11:40:00Z"

        page = self.get("now", self.folder(stale))
        text = text_of(page)
        self.assertIn("4 things needed you at 11:40", text)
        self.assertIn("Work last read at 11:40, 20 min ago.", text)
        self.assertIn('class="read stale"', page)

    def test_a_failed_read_after_a_good_one_shows_the_old_items_and_the_band(self):
        def failed(manifest, both, plan):
            manifest["reads"].append({"feed": "work-status-both", "at": "2031-03-05T11:59:30Z", "exit": 1, "file": None})

        page = self.get("now", self.folder(failed))
        text = text_of(page)
        self.assertIn('class="read failed"', page)
        self.assertIn("Work: the read at 11:59 failed.", text)
        self.assertIn("Showing the read from 11:58, 1 min ago.", text)
        self.assertIn("4 things needed you at 11:58", text)
        self.assertEqual(re.findall(r'<span class="num">([^<]*)</span>', page), ["5012", "5017", "PR 5041", "5021", "5013"])

    def test_a_failed_read_with_no_earlier_one_is_the_no_read_page_with_status_200(self):
        def only_failed(manifest, both, plan):
            manifest["reads"] = [r for r in manifest["reads"] if r["feed"] != "work-status-both"]
            manifest["reads"].append({"feed": "work-status-both", "at": "2031-03-05T11:50:00Z", "exit": 2, "file": None})

        text = text_of(self.get("now", self.folder(only_failed)))
        self.assertIn("No read to show yet", text)
        self.assertIn("Work: the read at 11:50 failed (exit 2).", text)
        self.assertIn("There is no earlier read to show.", text)

    def test_no_read_at_all_says_not_read_yet(self):
        def none(manifest, both, plan):
            manifest["reads"] = [r for r in manifest["reads"] if r["feed"] != "work-status-both"]

        text = text_of(self.get("now", self.folder(none)))
        self.assertIn("No read to show yet", text)
        self.assertIn("Work: not read yet.", text)

    def test_one_thing_is_said_in_the_singular(self):
        def one(manifest, both, plan):
            both["needs"] = both["needs"][:1]
            both["not_listed"] = ""

        self.assertIn("1 thing needs you", text_of(self.get("now", self.folder(one))))


HEADING = "Listed, not waiting on you"


def counted_and_listed(page):
    """(the counted list, the section of rows that do not wait), each "" when the page has none."""
    counted = re.search(r'<ol class="needs">.*?</ol>', page, re.S)
    listed = re.search(r'<section class="others">.*?</section>', page, re.S)
    return (counted.group(0) if counted else ""), (listed.group(0) if listed else "")


class RowsNotForTheOwner(Variants):
    def all_false(self, manifest, both, plan):
        for need in both["needs"]:
            if need["number"] is not None:
                need["for_owner"] = False

    def test_the_section_is_outside_the_counted_list_with_no_wait_bar(self):
        counted, listed = counted_and_listed(self.get("now"))
        self.assertIn(HEADING, listed)
        for words in ("shaped, waiting", "Show the sowing month on each seed", "5013", "blocked by #5012",
                      'href="/ticket/5013"', "No pull request"):
            self.assertIn(words, listed)
        self.assertNotIn("5013", counted)
        for absent in ('class="wait"', 'class="age"', 'class="need"', 'class="needs"', "since 2031"):
            self.assertNotIn(absent, listed)

    def test_every_row_false_says_nothing_is_listed_and_shows_no_count(self):
        page = self.get("now", self.folder(self.all_false))
        counted, listed = counted_and_listed(page)
        self.assertEqual(counted, "")
        self.assertIn("5012", listed)
        self.assertNotIn('class="count"', page)
        self.assertIn("Nothing is listed as needing you.", page)
        self.assertLess(page.index("Nothing is listed as needing you."), page.index(HEADING))

    def test_every_row_false_and_all_read_says_nothing_needs_you(self):
        def change(manifest, both, plan):
            self.all_false(manifest, both, plan)
            both["not_read"] = []
            next(r for r in manifest["reads"] if r["at"] == "2031-03-05T11:58:30Z")["exit"] = 0

        page = self.get("now", self.folder(change))
        self.assertIn("Nothing needs you", page)
        self.assertLess(page.index("Nothing needs you"), page.index(HEADING))

    def test_every_row_false_in_a_stale_read_keeps_the_section_below_the_past_heading(self):
        def change(manifest, both, plan):
            self.all_false(manifest, both, plan)
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:50:00Z")]["at"] = "2031-03-05T11:30:00Z"
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:58:30Z")]["at"] = "2031-03-05T11:40:00Z"
            both["read_at"] = "2031-03-05T11:40:00Z"

        page = self.get("now", self.folder(change))
        self.assertIn("Nothing needed you at", page)
        self.assertIn(HEADING, page)
        self.assertLess(page.index("Nothing needed you at"), page.index(HEADING))

    def test_no_false_row_leaves_the_heading_out(self):
        """Pins unchanged behaviour: the page with no such row is the page as before."""
        def change(manifest, both, plan):
            both["needs"] = [need for need in both["needs"] if need.get("for_owner") is not False]

        page = self.get("now", self.folder(change))
        self.assertNotIn(HEADING, page)
        self.assertIn('aria-label="4 waiting">4<', page)


class VariantsOfWork(Variants):
    def test_no_plan_read_puts_every_running_ticket_under_not_in_a_lane(self):
        def no_plan(manifest, both, plan):
            manifest["reads"] = [r for r in manifest["reads"] if r["feed"] != "plan-view"]

        page = self.get("work", self.folder(no_plan))
        text = text_of(page)
        self.assertIn("Not in a lane", text)
        self.assertIn("Plan: not read yet.", text)
        self.assertNotIn("Showing the read from", text)
        self.assertNotIn("Seed catalogue", text)
        self.assertIn('<a href="/ticket/5011">5011</a>', page)

    def test_a_stale_work_read_puts_the_heading_in_the_past(self):
        def stale(manifest, both, plan):
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:50:00Z")]["at"] = "2031-03-05T11:30:00Z"
            manifest["reads"][read_at(manifest, "work-status-both", "2031-03-05T11:58:30Z")]["at"] = "2031-03-05T11:40:00Z"

        text = text_of(self.get("work", self.folder(stale)))
        self.assertIn("4 sessions were running at 11:40", text)
        self.assertIn("Sessions may have started or ended since.", text)

    def test_a_failed_work_read_shows_the_band_and_the_last_good_one(self):
        def failed(manifest, both, plan):
            manifest["reads"].append({"feed": "work-status-both", "at": "2031-03-05T11:59:30Z", "exit": 1, "file": None})

        page = self.get("work", self.folder(failed))
        text = text_of(page)
        self.assertIn('class="read failed"', page)
        self.assertIn("Work: the read at 11:59 failed.", text)
        self.assertIn("Showing the read from 11:58", text)
        self.assertIn("4 sessions were running at 11:58", text)

    def test_a_work_read_that_never_succeeded_says_so_and_still_shows_the_lanes(self):
        def only_failed(manifest, both, plan):
            manifest["reads"] = [r for r in manifest["reads"] if r["feed"] != "work-status-both"]
            manifest["reads"].append({"feed": "work-status-both", "at": "2031-03-05T11:50:00Z", "exit": 2, "file": None})

        text = text_of(self.get("work", self.folder(only_failed)))
        self.assertIn("There is no earlier read to show.", text)
        self.assertIn("Seed catalogue (lane A)", text)

    def test_no_running_session_is_said_plainly(self):
        def quiet(manifest, both, plan):
            both["running"] = {"claude": 0, "codex": 0, "unknown": 0}
            for launch in both["launches"]:
                launch["state"], launch["end"] = "ended", "2031-03-05T11:00:00Z"

        text = text_of(self.get("work", self.folder(quiet)))
        self.assertIn("No sessions are running", text)
        self.assertNotIn("builder, running", text)

    def test_a_ticket_in_a_lane_is_not_also_listed_loose(self):
        text = text_of(self.get("work"))
        self.assertEqual(text.count("Import the seed list from a spreadsheet"), 1)


HOSTILE = (
    "<script>alert(1)</script>", '"><img src=x onerror=y>', "&amp;", "{{7*7}}",
)
HOSTILE_URLS = ("javascript:alert(1)", "http://x.example/p", 'https://x.example/a"onmouseover="y', "https://x.example/plain")


class HostileStrings(Variants):
    def hostile(self, manifest, both, plan):
        a, b, c, d = HOSTILE
        for need, text in zip(both["needs"], (a, b, c, d)):
            need["title"], need["labels"], need["lines"] = text, [text], [text]
        both["not_listed"] = b
        both["not_read"] = [c]
        for launch, text in zip(both["launches"], (a, b, c, d)):
            launch["model"] = text
        template = copy.deepcopy(both["launches"][0]["prs"][0])
        launch = next(launch for launch in both["launches"] if launch["ticket"] == 5012)
        launch["prs"] = []
        for number, url in enumerate(HOSTILE_URLS, 6001):
            launch["prs"].append({**template, "number": number, "url": url, "state": "open"})
        for goal, text in zip(plan["period"]["goals"], (a, b, c, d)):
            goal["title"] = text
            goal["status"] = text
            for ticket in goal["tickets"]:
                ticket["title"] = text
                ticket["state_text"] = text

    def pages(self):
        folder = self.folder(self.hostile)
        return {name: self.get(name, folder) for name in ("now", "work")}

    def test_no_markup_is_made_from_a_string_of_the_data(self):
        for name, page in self.pages().items():
            with self.subTest(page=name):
                self.assertNotIn("<script", page)
                self.assertNotIn("<img", page)
                self.assertNotIn('onmouseover="', page)
                self.assertIn("&lt;script&gt;", page)
                self.assertIn("&amp;amp;", page)

    def test_a_template_expression_in_the_data_is_shown_as_it_is(self):
        page = self.pages()["now"]
        self.assertIn('<span class="tag">{{7*7}}</span>', page)

    def test_only_an_https_url_without_a_space_becomes_an_href_and_its_quote_is_escaped(self):
        for name, page in self.pages().items():
            with self.subTest(page=name):
                hrefs = re.findall(r'href="([^"]*)"', page)
                self.assertNotIn("javascript:alert(1)", " ".join(hrefs))
                self.assertNotIn("http://x.example/p", " ".join(hrefs))
                self.assertIn("https://x.example/plain", hrefs)
                self.assertIn("https://x.example/a&#34;onmouseover=&#34;y", hrefs)
                for href in hrefs:
                    self.assertTrue(href.startswith(("/", "https://")), href)

    def test_a_repository_name_that_is_not_two_plain_names_gives_no_ticket_link(self):
        for repo in ('a/b"onmouseover="y', "x/y z", "a/../b", "a"):
            with self.subTest(repo=repo):
                folder = self.folder(lambda manifest, both, plan: both.update(repo=repo))
                page = self.get("now", folder)
                self.assertNotIn('onmouseover="', page)
                self.assertNotIn("/issues/", page)
                self.assertNotIn("Ticket 5012", page)

    def test_a_ticket_link_is_made_for_a_plain_repository(self):
        folder = self.folder(lambda manifest, both, plan: both.update(repo="a-b/c.d_e"))
        self.assertIn('href="https://github.com/a-b/c.d_e/issues/5012"', self.get("now", folder))

    def test_no_template_marks_text_safe_and_every_link_from_the_data_goes_through_the_filter(self):
        for path in sorted((ROOT / "fell" / "shell" / "templates").glob("*.html")):
            body = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\|\s*safe(?!_link)\b", body), path.name)
            for token in ("autoescape", "Markup"):
                self.assertNotIn(token, body, path.name)
            filtered = set(re.findall(r"\{% set (\w+) = [^%]*\|safe_link %\}", body))
            for href in re.findall(r'href="([^"]*)"', body):
                if not href.startswith("/"):
                    self.assertRegex(href, r"^\{\{ (\w+) \}\}$", (path.name, href))
                    self.assertIn(href[3:-3], filtered, (path.name, href))


class Assets(Variants):
    def test_the_stylesheet_is_served_as_it_is(self):
        response = self.client().get("/assets/fell.css", headers=GOOD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_data(), (DESIGN / "fell.css").read_bytes())
        self.assertTrue(response.headers["Content-Type"].startswith("text/css"))

    def test_the_font_is_the_decoded_file_with_its_type_named_even_when_the_machines_table_is_empty(self):
        with mock.patch("mimetypes.guess_type", return_value=(None, None)), mock.patch("mimetypes.types_map", {}):
            response = self.client().get("/assets/manrope.woff2", headers=GOOD)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "font/woff2")
        self.assertTrue(response.get_data().startswith(b"wOF2"))
        encoded = (DESIGN / "fonts" / "manrope.woff2.b64").read_bytes()
        self.assertEqual(response.get_data(), base64.b64decode(encoded))

    def test_nothing_else_is_served_not_the_design_folder_its_screens_or_a_static_folder(self):
        client = self.client()
        for path in ("/assets/", "/assets/fonts/OFL.txt", "/assets/screens/now.html", "/assets/../fell.css",
                     "/design/fell.css", "/static/fell.css", "/screens/now.html", "/nope", "/assets/manrope.woff2/x"):
            with self.subTest(path=path):
                self.assertEqual(client.get(path, headers=GOOD).status_code, 404)

    def test_every_link_and_source_in_a_page_is_on_this_machine(self):
        for name in ("now", "work"):
            page = self.get(name)
            for attribute in re.findall(r'<link[^>]*href="([^"]*)"', page) + re.findall(r'\ssrc="([^"]*)"', page):
                self.assertTrue(attribute.startswith("/assets/"), attribute)
            self.assertNotIn("googleapis", page)
            self.assertNotIn("gstatic", page)
            self.assertIn("url(/assets/manrope.woff2)", page)

    def test_no_file_of_the_app_names_another_site_for_a_font(self):
        for path in (ROOT / "fell").rglob("*"):
            if path.is_file() and path.suffix in (".py", ".html"):
                body = path.read_text(encoding="utf-8")
                self.assertNotIn("googleapis", body, path)
                self.assertNotIn("gstatic", body, path)


class TheFontFile(unittest.TestCase):
    def test_the_decoded_bytes_are_the_published_files_by_hash(self):
        encoded = (DESIGN / "fonts" / "manrope.woff2.b64").read_bytes()
        decoded = base64.b64decode(b"".join(encoded.split()), validate=True)
        self.assertEqual(hashlib.sha256(decoded).hexdigest(), FONT_SHA256)
        self.assertTrue(decoded.startswith(b"wOF2"))

    def test_the_licence_file_is_beside_it_and_nothing_else_is(self):
        self.assertGreater((DESIGN / "fonts" / "OFL.txt").stat().st_size, 0)
        self.assertEqual(sorted(p.name for p in (DESIGN / "fonts").iterdir()), ["OFL.txt", "manrope.woff2.b64"])


class TheCommandLine(Variants):
    def run_main(self, argv, env):
        out, err = io.StringIO(), io.StringIO()
        return main(argv, env, out, err), out.getvalue(), err.getvalue()

    def test_page_prints_the_page_and_exits_0(self):
        code, out, err = self.run_main(["page", "now"], {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)})
        self.assertEqual((code, err), (0, ""))
        self.assertIn("4 things need you", out)

    def test_an_unset_source_exits_1_before_any_page(self):
        code, out, err = self.run_main(["page", "now"], {})
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("FELL_SOURCE", err)
        self.assertEqual(err.count("\n"), 1)

    def test_an_unreadable_sample_exits_2_with_one_line(self):
        code, out, err = self.run_main(["page", "work"], {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(Path(self.tmp.name) / "none")})
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.count("\n"), 1)

    def test_a_usage_mistake_exits_3(self):
        for argv in ([], ["serve", "now"], ["page"], ["page", "plan"], ["nope"]):
            with self.subTest(argv=argv):
                code, out, err = self.run_main(argv, {"FELL_SOURCE": "sample"})
                self.assertEqual(code, 3)
                self.assertIn("usage", err)


class SharedTemplates(Variants):
    def test_a_second_app_compiles_no_template(self):
        self.get("now")
        self.get("work")
        folder = self.folder()
        with mock.patch.object(Environment, "compile", autospec=True, side_effect=Environment.compile) as compiled:
            self.get("now", folder)
            self.get("work", folder)
        self.assertEqual(compiled.call_count, 0)


if __name__ == "__main__":
    unittest.main()
