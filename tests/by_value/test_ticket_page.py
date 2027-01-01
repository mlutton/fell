"""The Ticket page through the Flask test client and in-process command line."""

import io
import re
import shutil
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import Mock, patch

import sample_fixtures as fx
from compiled_templates import sharing
from fell.core.access import safe_url
from fell.core.shapes import parse_time
from fell.shell import app, sample
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[2]
NOW = parse_time("2031-03-05T12:00:00Z")
HOST = {"Host": "localhost:8420"}
QUESTION = "Are names that differ only in capitals duplicates?"
USAGE = "usage: python3 -m fell.shell.app (serve | page now | page work | page ticket <number> | page answers)\n"


class PageLinksAndClasses(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.hrefs = set()
        self.classes = set()
        self.feed(html)

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if "href" in attrs:
            self.hrefs.add(attrs["href"])
        self.classes.update(attrs.get("class", "").split())


def sample_client(reader=None, clock=lambda: NOW):
    reader = reader or sample.sample_ticket_reader(ROOT / "sample")
    return app.create_app(8420, app.Kept(), clock, read_ticket=reader).test_client()


def share_templates(case):
    """For one test: every app `app.create_app` builds, also inside `app.main`, shares compiled templates."""
    create = app.create_app
    patcher = patch.object(app, "create_app", lambda *args, **kwargs: sharing(create(*args, **kwargs)))
    patcher.start()
    case.addCleanup(patcher.stop)


class TicketPage(unittest.TestCase):
    def setUp(self):
        share_templates(self)

    def test_good_host_gets_a_ticket(self):
        result = sample_client().get("/ticket/5012", headers=HOST)
        self.assertEqual(result.status_code, 200)
        self.assertIn(QUESTION, result.get_data(as_text=True))

    def test_bad_host_empty_403_pin(self):
        result = app.create_app(8420, app.Kept(), lambda: NOW).test_client().get(
            "/ticket/5012", headers={"Host": "evil.test"}
        )
        self.assertEqual((result.status_code, result.data), (403, b""))

    def test_effective_host_cannot_replace_a_bad_host_for_a_ticket_read(self):
        reader = Mock(return_value=(0, fx.ticket_reads()[5012]))
        client = app.create_app(8420, app.Kept(), lambda: NOW, source="home", read_ticket=reader).test_client()
        for raw_host in (None, "other.test"):
            with self.subTest(raw_host=raw_host):
                response = client.get("/ticket/5012", headers=HOST, environ_overrides={app.RAW_HOST_HEADER: raw_host})
                self.assertEqual((response.status_code, response.data), (403, b""))
        reader.assert_not_called()

    def test_refused_paths_404_pin(self):
        client = app.create_app(8420, app.Kept(), lambda: NOW).test_client()
        paths = ("0", "abc", "-1", "+5", "05012", "1000000", "5012/", "7" * 7, "5" * 5000,
                 "%D9%A5%D9%A0%D9%A1%D9%A2", "%EF%BC%95", "/5012", "%2F5012")
        for path in paths:
            with self.subTest(path=path[:24], length=len(path)):
                self.assertEqual(client.get("/ticket/" + path, headers=HOST).status_code, 404)

    def assert_failed(self, result):
        self.assertEqual(result.status_code, 200)
        page = result.get_data(as_text=True)
        self.assertIn('class="read failed"', page)
        self.assertIn("No read is available yet.", page)

    def test_missing_and_unreadable_ticket_files_only_fail_the_ticket_read(self):
        self.assert_failed(sample_client().get("/ticket/5999", headers=HOST))
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(ROOT / "sample", folder, dirs_exist_ok=True)
            ticket = Path(folder) / "ticket-5012.json"
            bad_unicode = ticket.read_bytes().replace(b"duplicates?", b"duplicates?\\ud800")
            bad_key = ticket.read_bytes().replace(b'"labels":', b'"\\ud800": true, "labels":')
            for data in (b"not JSON", b" " * (sample.MAX_FILE_BYTES + 1), b"\xff",
                         b'{"a": 1, "a": 2}', bad_unicode, bad_key):
                with self.subTest(size=len(data)):
                    ticket.write_bytes(data)
                    self.assert_failed(sample_client(sample.sample_ticket_reader(folder)).get("/ticket/5012", headers=HOST))
                    out, err = io.StringIO(), io.StringIO()
                    code = app.main(["page", "ticket", "5012"], {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": folder}, out, err)
                    self.assertEqual((code, err.getvalue()), (0, ""))
                    self.assertIn('class="read failed"', out.getvalue())

    def test_home_pages_use_the_reader_and_home_cli_polls(self):
        def exercise(flask_app, host, port):
            self.assert_failed(flask_app.test_client().get("/ticket/5012", headers=HOST))

        env = {"FELL_SOURCE": "home", "FELL_HOME_CHECKOUT": "sample"}
        reader = Mock(return_value=(1, None))
        with patch.object(app, "start_poller"), patch.object(app, "poll_once") as poll, \
                patch.object(app, "start_cost_poller"), patch.object(app, "read_cost", return_value=(
                    "work-status-cost", "2031-03-05T11:30:00Z", 1, None,
                )), \
                patch.object(app, "run_ticket_in", return_value=reader):
            self.assertEqual(app.main(["serve"], env, io.StringIO(), io.StringIO(), run=exercise), 0)
            poll.assert_not_called()
            reader.assert_called_once_with(5012)
            reader.reset_mock()
            out = io.StringIO()
            self.assertEqual(app.main(["page", "ticket", "5012"], env, out, io.StringIO()), 0)
            poll.assert_called_once()
            reader.assert_called_once_with(5012)
            self.assertIn('class="read failed"', out.getvalue())

    def test_get_takes_the_clock_after_the_read(self):
        now = NOW

        def read(number):
            nonlocal now
            now += 5
            return 0, dict(fx.ticket_reads()[number], read_at="2031-03-05T12:00:03Z")

        reader = Mock(side_effect=read)
        page = sample_client(reader, lambda: now).get("/ticket/5012", headers=HOST).get_data(as_text=True)
        reader.assert_called_once_with(5012)
        self.assertIn("Ticket <b>read at 12:00", page)
        self.assertIn("A sample ticket", page)

    def test_get_only_reads_for_allowed_fetch_sites(self):
        cases = (
            ((), True), (("same-origin",), True), (("none",), True),
            (("cross-site",), False), (("same-site",), False), (("other",), False),
            (("",), False), (("same-origin", "same-origin"), False),
        )
        for sites, allowed in cases:
            with self.subTest(sites=sites):
                reader = Mock(return_value=(0, fx.ticket_reads()[5012]))
                client = app.create_app(8420, app.Kept(), lambda: NOW, source="home", read_ticket=reader).test_client()
                headers = [*HOST.items(), *(("Sec-Fetch-Site", value) for value in sites)]
                response = client.get("/ticket/5012", headers=headers)
                if allowed:
                    reader.assert_called_once_with(5012)
                    self.assertIn("A sample ticket", response.get_data(as_text=True))
                    continue
                reader.assert_not_called()
                self.assert_failed(response)
                first = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
                self.assertIn("A sample ticket", first)
                reader.reset_mock()
                later = client.get("/ticket/5012", headers=headers)
                reader.assert_not_called()
                self.assertEqual(later.status_code, 200)
                self.assertIn("A sample ticket", later.get_data(as_text=True))
                for refused in (response, later):
                    page = refused.get_data(as_text=True)
                    self.assertIn('class="read failed"', page)
                    self.assertIn("opened from another site", page)
                    self.assertIn('href="/ticket/5012"', page)

    def test_sample_ticket_shows_both_relation_titles(self):
        page = sample_client().get("/ticket/5011", headers=HOST).get_data(as_text=True)
        self.assertIn("Set up the seed catalogue", page)
        self.assertIn("Add the compost bin count", page)

    def test_relation_titles_are_escaped(self):
        _, value = sample.sample_ticket_reader(ROOT / "sample")(5011)
        value["ticket"]["blocked_by"][0]["title"] = "<script>x</script>"
        page = sample_client(lambda number: (0, value)).get("/ticket/5011", headers=HOST).get_data(as_text=True)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", page)
        self.assertNotIn("<script>x</script>", page)

    def test_failed_attempt_shows_last_good_with_read_and_attempt_times(self):
        value = fx.ticket_reads()[5012]
        reads = iter([(0, value), (1, None)])
        times = iter([NOW, NOW + 180])
        client = sample_client(lambda number: next(reads), lambda: next(times))
        first = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        later = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        self.assertIn("Ticket <b>read at 11:58, 1 min ago.", first)
        self.assertIn('class="read failed"', later)
        self.assertIn("Ticket: the read at 12:03 failed.", later)
        self.assertIn("Showing the read from 11:58, 4 min ago.", later)
        self.assertIn("A sample ticket", later)

    def test_the_first_good_ticket_is_evicted_after_fifty_one_distinct_reads(self):
        value = fx.ticket_reads()[5012]
        seen = set()

        def read(number):
            if number in seen:
                return 1, None
            seen.add(number)
            return 0, dict(value, number=number)

        client = sample_client(read)
        for number in range(5100, 5151):
            result = client.get(f"/ticket/{number}", headers=HOST)
            self.assertEqual(result.status_code, 200)
            self.assertIn("A sample ticket", result.get_data(as_text=True))
        self.assert_failed(client.get("/ticket/5100", headers=HOST))
        self.assertIn("A sample ticket", client.get("/ticket/5101", headers=HOST).get_data(as_text=True))

    def test_only_safe_url_fields_link_and_every_data_string_is_text(self):
        value = fx.ticket_reads()[5012]
        attack = '<script>alert(1)</script> "><img src=x onerror=1> {{ 7*7 }} javascript:alert(1) https://example.test/x'
        long = "https://example.test/" + "x" * 279
        value["ticket"].update(title=attack, labels=[attack], url="javascript:ticket")
        for section, scheme in (("blocked_by", "http://example.test/blocker"), ("blocks", "javascript:blocked")):
            value["ticket"][section] = [
                {"number": 5013, "title": "A related ticket", "state": "open", "repository": fx.REPO, "url": scheme}
            ]
        value["ticket"]["pulls"] = [fx.pull(5041, fx.REPO) | {"url": "http://example.test/pull"}]
        for section, url in (("scope", "http://example.test/scope"), ("newest", "javascript:newest"),
                             ("question", "http://example.test/question")):
            value[section].update(heading=attack, body="a\nb\n" + attack + "\n" + long, url=url)
            if section != "question":
                value[section]["author"] = attack
        value["question"]["answer_url"] = "javascript:answer"
        client = sample_client(lambda number: (0, value))
        html = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        self.assertNotIn("<script", html)
        self.assertNotIn("<img", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("{{ 7*7 }}", html)
        self.assertNotIn(" 49 ", html)
        self.assertEqual(html.count('<p class="text">a\nb\n'), 3)
        self.assertEqual(html.count(long + "</p>"), 3)
        hrefs = PageLinksAndClasses(html).hrefs
        self.assertEqual(hrefs, {"/now", "/work", "/assets/fell.css"})
        for url in ("javascript:ticket", "http://example.test/blocker", "javascript:blocked",
                    "http://example.test/pull", "http://example.test/scope", "javascript:newest",
                    "http://example.test/question"):
            self.assertIn(url, html)
        value["question"]["answered"] = True
        answered = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        self.assertIn("The question was answered.", answered)
        self.assertIn("javascript:answer", answered)
        self.assertNotIn('href="javascript:answer"', answered)
        value["question"]["answer_url"] = "https://example.test/answer"
        answered = client.get("/ticket/5012", headers=HOST).get_data(as_text=True)
        self.assertIn('href="https://example.test/answer"', answered)

    def test_sample_links_are_safe_and_classes_are_defined(self):
        client = sample_client()
        css = (ROOT / "design" / "fell.css").read_text(encoding="utf-8")
        defined = set(re.findall(r"\.([a-zA-Z_-][a-zA-Z_0-9-]*)", css))
        self.assertIn(".text{white-space:pre-wrap;overflow-wrap:anywhere}", css)
        for number in (5011, 5012, 5033, 5999):
            with self.subTest(number=number):
                html = client.get(f"/ticket/{number}", headers=HOST).get_data(as_text=True)
                page = PageLinksAndClasses(html)
                self.assertEqual(page.classes - defined, set())
                for href in page.hrefs - {"/now", "/work", "/assets/fell.css"}:
                    self.assertEqual(safe_url(href), href)

    def test_main_prints_sample_pages_and_refuses_an_invalid_number(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample")}
        cases = (("5012", 0, QUESTION, ""), ("5033", 0, "No scope is written yet.", ""), ("abc", 3, "", USAGE))
        for number, exit_code, line, error in cases:
            with self.subTest(number=number):
                out, err = io.StringIO(), io.StringIO()
                self.assertEqual(app.main(["page", "ticket", number], env, out, err), exit_code)
                self.assertEqual(err.getvalue(), error)
                if line:
                    self.assertEqual(out.getvalue().count(line), 1)
                    self.assertIn('aria-label="4 waiting"', out.getvalue())
                    self.assertIn("Home checkout not read", out.getvalue())
                    self.assertIn("Plan: the read at 11:57 failed.", out.getvalue())
                    self.assertIn("Work <b>read at 11:58, 1 min ago.", out.getvalue())
                else:
                    self.assertEqual(out.getvalue(), "")


class SharedTemplates(unittest.TestCase):
    def setUp(self):
        share_templates(self)

    def test_a_second_app_compiles_no_template(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample")}

        def serve():
            self.assertEqual(sample_client().get("/ticket/5012", headers=HOST).status_code, 200)
            self.assertEqual(app.main(["page", "ticket", "5012"], env, io.StringIO(), io.StringIO()), 0)

        serve()
        with patch.object(Environment, "compile", autospec=True, side_effect=Environment.compile) as compiled:
            serve()
        self.assertEqual(compiled.call_count, 0)
