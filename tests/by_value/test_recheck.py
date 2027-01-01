"""Tests of Recheck now: the decisions of `fell.core.recheck` by value, and the route of
`fell.shell.app` through the Flask test client with a gate clock the test moves and a copy of the
sample it changes."""

import html
import io
import secrets
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from fell.core.recheck import needs_read, recheck_allowed, recheck_result, seen_rows
from fell.shell import app as shell_app
from fell.shell.app import Kept, ReadGate, create_app, main, poll_once

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"
PORT = 8420
HOST = f"localhost:{PORT}"
ORIGIN = f"http://{HOST}"
REMOTE = "fell.example:8430"
FORM = "application/x-www-form-urlencoded"
LINES = (
    "The recheck did not give a fresh read.", "Checked at", "Dropped off:", "Nothing dropped off.",
)


class NeedsRead(unittest.TestCase):
    def test_a_read_is_needed_unless_one_answers_the_caller(self):
        t = 1000
        rows = (
            (None, False, True),
            (t, False, False), (t, True, False), (t + 40, False, False), (t + 40, True, False),
            (t - 10, True, False), (t - 11, True, True),
            (t - 1, False, True),
        )
        for started, by_press, expected in rows:
            with self.subTest(started=started, by_press=by_press):
                self.assertIs(needs_read(started, by_press, t), expected)


class RecheckAllowed(unittest.TestCase):
    def test_only_the_page_s_own_origin_and_a_same_origin_fetch_are_allowed(self):
        good = (ORIGIN,)
        rows = (
            (good, (), True),
            (good, ("same-origin",), True),
            ((), (), False),
            (("",), (), False),
            ((ORIGIN, ORIGIN), (), False),
            ((ORIGIN, " http://evil.example"), (), False),
            (("null",), (), False),
            ((f"https://{HOST}",), (), False),
            (("http://evil.example",), (), False),
            ((f"http://localhost:{PORT + 1}",), (), False),
            ((f"http://LOCALHOST:{PORT}",), (), False),
            ((ORIGIN + "/",), (), False),
            (good, ("cross-site",), False),
            (good, ("same-site",), False),
            (good, ("none",), False),
            (good, ("",), False),
            (good, ("same-origin", "same-origin"), False),
        )
        for origins, fetch_sites, expected in rows:
            with self.subTest(origins=origins, fetch_sites=fetch_sites):
                self.assertIs(recheck_allowed(origins, fetch_sites, HOST), expected)

    def test_a_missing_host_is_refused(self):
        self.assertFalse(recheck_allowed((ORIGIN,), (), None))
        self.assertFalse(recheck_allowed(("http://",), (), ""))


def view(items=(), others=(), *, mode="items", state="fresh", not_read=()):
    return {
        "mode": mode, "read_state": state, "read_at": None if mode == "unread" else "2031-03-05T11:58:30Z",
        "not_read": list(not_read), "items": [{"number": n} for n in items], "others": [{"number": n} for n in others],
    }


SEEN = ((5017, "5017", "Font"), (5041, "PR 5041", "Import"))


class RecheckResult(unittest.TestCase):
    def test_each_case(self):
        font = {"label": "5017", "title": "Font", "listed": False}
        rows = (
            ("a number gone is named", True, view([5041]), SEEN, "dropped", [font]),
            ("moved to the others", True, view([5041], [5017]), SEEN, "dropped", [{**font, "listed": True}]),
            ("still counted under another kind", True, view([5017, 5041]), SEEN, "nothing", []),
            ("a row of the others that goes", True, view([5017, 5041]), SEEN, "nothing", []),
            ("new items", True, view([5017, 5041, 6000], [6001]), SEEN, "nothing", []),
            ("nothing gone", True, view([5041, 5017]), SEEN, "nothing", []),
            ("in part", True, view([], not_read=["org/x"]), SEEN, "partial", []),
            ("not successful", False, view([]), SEEN, "failed", []),
            ("stale", True, view([], state="stale"), SEEN, "failed", []),
            ("failed", True, view([], state="failed"), SEEN, "failed", []),
            ("unread", True, view(mode="unread", state="none"), SEEN, "failed", []),
            ("nothing seen", True, view([]), (), "nothing", []),
            ("seen twice", True, view([5041]), (SEEN[0], SEEN[0], SEEN[1]), "dropped", [font]),
            ("two gone, in the order seen", True, view([]), (SEEN[1], SEEN[0]), "dropped",
             [{"label": "PR 5041", "title": "Import", "listed": False}, font]),
            ("failed and in part", False, view([], not_read=["org/x"]), SEEN, "failed", []),
            ("stale and in part", True, view([], state="stale", not_read=["org/x"]), SEEN, "failed", []),
        )
        for name, success, shown, seen, kind, dropped in rows:
            with self.subTest(name):
                result = recheck_result(success, shown, seen)
                self.assertEqual((result["kind"], result["dropped"]), (kind, dropped))
                self.assertEqual(result["at"], None if kind == "failed" else "11:58")

    def test_the_fields_are_read_into_rows(self):
        self.assertEqual(seen_rows(["5017", "PR 5041"], ["Font", ""]), ((5017, "5017", "Font"), (5041, "PR 5041", "")))
        self.assertEqual(seen_rows([], []), ())

    def test_the_fields_refuse_what_is_not_a_list_of_numbers(self):
        self.assertIsNone(seen_rows(["5017"], []))
        self.assertIsNone(seen_rows([], ["Font"]))
        for label in ("", "x", "PR ", "\u00b2", "\u0661\u0662", "1234567890", "1" * 5000, "PR -1", " 1", "PR PR 1"):
            with self.subTest(label=label[:20]):
                self.assertIsNone(seen_rows([label], ["Font"]))


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def fields_of(page):
    """The form's hidden fields, as pairs a browser would send."""
    return [(name, html.unescape(value))
            for name, value in re.findall(r'<input type="hidden" name="(seen(?:_title)?)" value="([^"]*)">', page)]


class Sample(unittest.TestCase):
    """A copy of the sample with `not_read` empty, the app over it, and a gate on a clock the test moves."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "sample"
        shutil.copytree(SAMPLE, self.folder)
        self.change(not_read=[])
        self.clock = Clock()
        self.reads = 0

    def change(self, *, not_read=None, needs=None):
        path = self.folder / "work-status-both.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        if not_read is not None:
            value["not_read"] = not_read
        if needs is not None:
            value["needs"] = needs(value["needs"])
        path.write_text(json.dumps(value), encoding="utf-8")

    def make_app(self, *, reader=True, remote=None, raising=False):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(self.folder)}
        reads, now = shell_app._read_sample(env)
        kept = Kept(reads)

        def read():
            self.reads += 1
            if raising:
                raise RuntimeError("the read broke")
            return poll_once(env, None, lambda: (None, None), kept, now)

        gate = ReadGate(read, self.clock)
        recheck = (lambda: gate.read(by_press=True)) if reader else None
        return create_app(PORT, kept, lambda: now, remote=remote, recheck=recheck)

    def page(self, client):
        response = client.get("/now", headers={"Host": HOST})
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def press(self, client, fields, **headers):
        sent = {"Host": HOST, "Origin": ORIGIN, **headers}
        return client.post("/now/recheck", data=urlencode(fields), content_type=FORM, headers=sent)


class RecheckRoute(Sample):
    def test_the_page_carries_each_counted_row(self):
        client = self.make_app().test_client()
        page = self.page(client)
        self.assertIn('<form class="row recheck" method="post" action="/now/recheck">', page)
        self.assertEqual([value for name, value in fields_of(page) if name == "seen"],
                         ["5012", "5017", "PR 5041", "5021"])
        self.assertIn(("seen_title", "Choose the label font"), fields_of(page))
        for line in LINES:
            self.assertNotIn(line, page)

    def test_the_form_is_there_when_the_view_is_empty_and_when_it_is_unread(self):
        self.change(needs=lambda needs: [])
        empty = self.page(self.make_app().test_client())
        self.assertIn('action="/now/recheck"', empty)
        self.assertEqual(fields_of(empty), [])
        manifest = self.folder / "reads.json"
        value = json.loads(manifest.read_text(encoding="utf-8"))
        value["reads"] = [read for read in value["reads"] if read["feed"] != "work-status-both"]
        manifest.write_text(json.dumps(value), encoding="utf-8")
        unread = self.page(self.make_app().test_client())
        self.assertIn("No read to show yet", unread)
        self.assertIn('action="/now/recheck"', unread)

    def test_with_no_reader_there_is_no_form_and_no_path(self):
        client = self.make_app(reader=False).test_client()
        self.assertNotIn("/now/recheck", self.page(client))
        self.assertEqual(self.press(client, []).status_code, 404)

    def test_a_press_names_what_dropped_off_above_the_list(self):
        client = self.make_app().test_client()
        fields = fields_of(self.page(client))
        self.change(needs=lambda needs: [need for need in needs if need["number"] != 5017])
        response = self.press(client, fields)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        page = response.get_data(as_text=True)
        line = "Checked at 11:58. Dropped off: 5017 Choose the label font."
        self.assertIn(line, page)
        self.assertLess(page.index(line), page.index('<ol class="needs">'))
        self.assertIn("3 things need you", page)

    def test_two_dropped_items_are_named_in_one_line_and_a_listed_one_says_so(self):
        client = self.make_app().test_client()
        fields = fields_of(self.page(client))

        def change(needs):
            kept = [need for need in needs if need["number"] != 5041]
            for need in kept:
                if need["number"] == 5017:
                    need["for_owner"] = False
            return kept

        self.change(needs=change)
        page = self.press(client, fields).get_data(as_text=True)
        self.assertIn("Dropped off: 5017 Choose the label font (listed below); "
                      "PR 5041 Import the seed list from a spreadsheet.</p>", page)

    def test_nothing_changed_says_nothing_dropped_off_and_a_later_get_says_nothing(self):
        client = self.make_app().test_client()
        page = self.press(client, fields_of(self.page(client))).get_data(as_text=True)
        self.assertIn("Checked at 11:58. Nothing dropped off.", page)
        later = self.page(client)
        for line in LINES:
            self.assertNotIn(line, later)

    def test_a_partial_read_names_nothing(self):
        client = self.make_app().test_client()
        fields = fields_of(self.page(client))
        self.change(not_read=["sample-org/sample-extras"],
                    needs=lambda needs: [need for need in needs if need["number"] != 5017])
        page = self.press(client, fields).get_data(as_text=True)
        self.assertIn("Checked at 11:58, in part. Nothing is named as dropped off.", page)
        self.assertNotIn("Dropped off:", page)

    def test_an_unreadable_copy_keeps_the_old_list_and_a_later_press_succeeds(self):
        client = self.make_app().test_client()
        fields = fields_of(self.page(client))
        saved = (self.folder / "reads.json").read_bytes()
        (self.folder / "reads.json").write_text("not json", encoding="utf-8")
        page = self.press(client, fields).get_data(as_text=True)
        self.assertIn("The recheck did not give a fresh read. Nothing is named as dropped off.", page)
        self.assertIn("4 things need you", page)
        (self.folder / "reads.json").write_bytes(saved)
        self.clock.now += 11
        again = self.press(client, fields).get_data(as_text=True)
        self.assertIn("Nothing dropped off.", again)
        self.assertEqual(self.reads, 2)

    def test_a_reader_that_raises_is_a_failed_recheck_that_keeps_the_list(self):
        app = self.make_app(raising=True)
        client = app.test_client()
        fields = fields_of(self.page(client))
        with mock.patch.object(app.logger, "exception") as logged:
            response = self.press(client, fields)
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("The recheck did not give a fresh read.", page)
        self.assertIn("4 things need you", page)
        self.assertEqual(logged.call_count, 1)


class RecheckRefused(Sample):
    def assert_refused(self, client, status, **request):
        request.setdefault("method", "POST")
        request.setdefault("headers", {"Host": HOST, "Origin": ORIGIN})
        if request["method"] == "POST":
            request.setdefault("content_type", FORM)
        response = client.open("/now/recheck", **request)
        self.assertEqual(response.status_code, status)
        self.assertEqual(self.reads, 0)
        return response

    def test_each_refusal_gives_its_status_and_reads_nothing(self):
        client = self.make_app().test_client()
        for method in ("GET", "HEAD"):
            with self.subTest(method=method):
                self.assert_refused(client, 405, method=method)
        self.assert_refused(client, 200, method="OPTIONS")
        for content_type in ("text/plain", "multipart/form-data; boundary=x", "application/json", None):
            with self.subTest(content_type=content_type):
                self.assert_refused(client, 415, content_type=content_type)
        self.assert_refused(client, 413, data=b"a" * 130001)
        for origin in (None, "", f"{ORIGIN}, {ORIGIN}", "null", f"https://{HOST}", "http://evil.example",
                       f"http://localhost:{PORT + 1}", f"http://LOCALHOST:{PORT}", ORIGIN + "/"):
            with self.subTest(origin=origin):
                headers = {"Host": HOST} if origin is None else {"Host": HOST, "Origin": origin}
                response = self.assert_refused(client, 403, headers=headers)
                self.assertEqual(response.get_data(as_text=True).count("\n"), 1)
        for site in ("cross-site", "same-site", "none", "", "same-origin, same-origin"):
            with self.subTest(site=site):
                self.assert_refused(client, 403, headers={"Host": HOST, "Origin": ORIGIN, "Sec-Fetch-Site": site})
        for body in ("seen=1", "seen_title=x", "seen=x&seen_title=y", "seen=" + "1" * 5000 + "&seen_title=y",
                     b"seen=1&seen_title=\xff"):
            with self.subTest(body=body[:20]):
                self.assert_refused(client, 400, data=body)

    def test_the_form_checks_run_in_order(self):
        client = self.make_app().test_client()
        bad = {"Host": HOST, "Origin": "http://evil.example"}
        self.assert_refused(client, 415, headers=bad, content_type="text/plain")
        self.assert_refused(client, 413, headers=bad, data=b"a" * 130001)
        self.assert_refused(client, 403, headers=bad, data="seen=x")

    def test_a_bad_host_is_403_and_empty_whatever_the_method(self):
        client = self.make_app().test_client()
        for method in ("POST", "GET", "HEAD", "OPTIONS", "PUT"):
            with self.subTest(method=method, header="Host"):
                response = self.assert_refused(
                    client, 403, method=method, headers={"Host": "evil.example", "Origin": "http://evil.example"})
                self.assertEqual(response.get_data(), b"")
            with self.subTest(method=method, header="as sent"):
                response = self.assert_refused(
                    client, 403, method=method, headers={"Host": HOST, "Origin": "http://evil.example"},
                    environ_overrides={"fell.raw_host": "evil.example"})
                self.assertEqual(response.get_data(), b"")

    def test_the_pages_read_nothing(self):
        client = self.make_app().test_client()
        for path in ("/now", "/work"):
            self.assertEqual(client.get(path, headers={"Host": HOST}).status_code, 200)
        self.assertEqual(self.reads, 0)

    def test_a_local_press_and_a_forwarded_one_are_accepted(self):
        client = self.make_app(remote=REMOTE).test_client()
        self.assertEqual(self.press(client, []).status_code, 200)
        self.clock.now += 11
        forwarded = {"Host": REMOTE, "Origin": f"http://{REMOTE}", "X-Forwarded-For": "100.64.0.1"}
        self.assertEqual(self.press(client, [], **forwarded).status_code, 200)
        self.assertEqual(self.reads, 2)


class RecheckSharesThePollersRead(unittest.TestCase):
    def test_a_poll_just_after_a_press_reads_nothing(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        env = {"FELL_SOURCE": "home", "FELL_HOME_CHECKOUT": "/a/checkout", "FELL_STATE_DIR": state.name}
        secret = secrets.token_urlsafe(24)
        secret_file = Path(state.name) / "post-secret"
        secret_file.write_text(secret, encoding="ascii")
        env["FELL_SECRET_FILE"] = str(secret_file)
        polls, statuses = [], []

        def run(app, host, port):
            client = app.test_client()
            client.set_cookie("fell_key", secret, domain="127.0.0.1")
            response = client.post(
                "/now/recheck", data="", content_type=FORM,
                headers={"Host": f"127.0.0.1:{port}", "Origin": f"http://127.0.0.1:{port}"})
            statuses.append(response.status_code)
            polls[0]()

        with mock.patch.object(shell_app, "start_poller", side_effect=lambda poll, stop: polls.append(poll)), \
                mock.patch.object(shell_app, "start_cost_poller"), \
                mock.patch.object(shell_app, "run_command", return_value=(1, None)) as commands, \
                mock.patch("fell.shell.checkout.run_command", return_value=(1, None)):
            code = main(["serve"], env, io.StringIO(), io.StringIO(), run=run)
        self.assertEqual((code, statuses, commands.call_count), (0, [200], 2))


if __name__ == "__main__":
    unittest.main()
