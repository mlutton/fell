"""Ticket answers through the Flask client, with a runner that only records values."""

import io
import re
import secrets
import unittest
from http.client import HTTPMessage
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

import sample_fixtures as fx
from jinja2 import BytecodeCache, Environment
from werkzeug.datastructures import MultiDict

from fell.core.access import safe_url
from fell.shell import app
from fell.shell.sample import AnswerStarted
from test_ticket_page import HOST, NOW, ROOT, PageLinksAndClasses, sample

PAGE = "/ticket/5012"
POST = PAGE + "/answer"
TEXT = "Keep this answer."
URL = "https://github.com/sample-org/sample-home/issues/5012#comment"
FORM = '<form method="post" action="/ticket/5012/answer"'
TOKEN = re.compile(r'<input type="hidden" name="token" value="([^"]+)">')


class CompiledTemplates(BytecodeCache):
    """Compiled templates kept in memory, so each new app need not compile them again."""

    def __init__(self):
        self.code = {}

    def load_bytecode(self, bucket):
        if bucket.key in self.code:
            bucket.bytecode_from_string(self.code[bucket.key])

    def dump_bytecode(self, bucket):
        self.code[bucket.key] = bucket.bytecode_to_string()


COMPILED = CompiledTemplates()


def ticket_app(clock=lambda: NOW, **kwargs):
    secret = secrets.token_urlsafe(24)
    flask_app = app.create_app(8420, app.Kept(), clock, secret=secret, **kwargs)
    if kwargs.get("source") == "home":
        def client_with_secret(*args, **options):
            client = app.Flask.test_client(flask_app, *args, **options)
            client.set_cookie("fell_key", secret)
            return client

        flask_app.test_client = client_with_secret
    flask_app.jinja_env.bytecode_cache = COMPILED
    return flask_app


def body(response):
    return response.get_data(as_text=True)


class AnswerPage(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.reads = []
        self.end = ("exited", 0, URL + "\n", "")
        self.flask_app = ticket_app(source="home", run_answer=self.run_answer, read_ticket=self.read_ticket)
        self.client = self.flask_app.test_client()

    def read_ticket(self, number):
        self.reads.append(number)
        return sample.sample_ticket_reader(ROOT / "sample")(number)

    def run_answer(self, number, text):
        self.calls.append((number, text))
        if isinstance(self.end, Exception):
            raise self.end
        return self.end

    def form_token(self, response):
        tokens = TOKEN.findall(body(response))
        self.assertEqual(len(tokens), 1)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        return tokens[0]

    def form(self, page=PAGE, client=None):
        return self.form_token((client or self.client).get(page, headers=HOST))

    def post(self, token, *, text=TEXT, headers=(), client=None):
        data = {}
        if token is not None:
            data["token"] = token
        if text is not None:
            data["text"] = text
        return (client or self.client).post(POST, data=data, headers=[*HOST.items(), *headers])

    def assert_form_kept(self, response, status, old_token, text=TEXT):
        self.assertEqual(response.status_code, status)
        page = body(response)
        self.assertIn("<html", page)
        self.assertIn("Newest comment", page)
        self.assertIn("Current scope", page)
        self.assertIn(FORM, page)
        self.assertIn(text + "</textarea>", page)
        self.assertNotEqual(self.form_token(response), old_token)
        for href in PageLinksAndClasses(page).hrefs - {"/now", "/work", "/assets/fell.css", PAGE}:
            self.assertEqual(safe_url(href), href)

    def test_form_cookie_no_store_and_failed_read(self):
        response = self.client.get(PAGE, headers=HOST)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body(response).count(FORM), 1)
        self.assertIn("Your answer", body(response))
        self.assertIn("Posts a comment on ticket 5012 under your name", body(response))
        first = self.form_token(response)
        cookie = response.headers["Set-Cookie"]
        for value in ("fell_browser=", "HttpOnly", "SameSite=Strict", "Path=/"):
            self.assertIn(value, cookie)
        self.assertNotIn("Max-Age", cookie)
        self.assertNotIn("Expires", cookie)
        response = self.client.get(PAGE, headers=HOST)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertNotEqual(self.form_token(response), first)
        failed = self.client.get("/ticket/5999", headers=HOST)
        self.assertIn('class="read failed"', body(failed))
        self.assertIn('action="/ticket/5999/answer"', body(failed))
        self.form_token(failed)

    def test_posts_once_then_replay_gets_a_fresh_form(self):
        token = self.form()
        prior_reads = len(self.reads)
        response = self.post(token, headers=(("Origin", "http://localhost:8420"), ("Sec-Fetch-Site", "same-origin")))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("Set-Cookie", response.headers)
        page = body(response)
        self.assertIn("Your answer is posted", page)
        self.assertIn(TEXT, page)
        self.assertIn("Newest comment", page)
        self.assertIn("Current scope", page)
        self.assertIn(f'href="{URL}"', page)
        self.assertNotIn("<textarea", page)
        self.assertEqual(self.reads[prior_reads:], [5012])
        replay = self.post(token)
        self.assert_form_kept(replay, 403, token)
        self.assertIn("Reload", body(replay))
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_missing_token_keeps_text_and_the_new_browser_can_retry(self):
        text = "é" * 10000
        refusal = self.post(None, text=text)
        self.assert_form_kept(refusal, 403, None, text=text)
        self.assertIn("Set-Cookie", refusal.headers)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.post(self.form_token(refusal)).status_code, 200)

    def test_wrong_browser_and_wrong_ticket(self):
        token = self.form()
        other = self.flask_app.test_client()
        self.form(client=other)
        for presented, client in ((token, other), (self.form("/ticket/5011"), self.client)):
            with self.subTest(presented=presented == token):
                self.assert_form_kept(self.post(presented, client=client), 403, presented)
        self.assertEqual(self.calls, [])

    def test_unrecognised_and_duplicate_browser_headers(self):
        token = self.form()
        for headers in (
            (("Origin", "https://evil.test"),),
            (("Origin", ""),),
            (("Origin", "http://localhost:8420"), ("Origin", "https://evil.test")),
            (("Origin", "http://localhost:8420"), ("Origin", "")),
            (("Host", "LOCALHOST:8420"),),
            (("Sec-Fetch-Site", "cross-site"),),
            (("Sec-Fetch-Site", ""),),
            (("Sec-Fetch-Site", "same-origin"), ("Sec-Fetch-Site", "cross-site")),
        ):
            with self.subTest(headers=headers):
                if headers[0][0] == "Host":
                    response = self.client.post(
                        POST, data={"token": token, "text": TEXT},
                        headers={"Host": "LOCALHOST:8420", "Origin": "http://localhost:8420"},
                    )
                else:
                    response = self.post(token, headers=headers)
                self.assert_form_kept(response, 403, token)
                self.assertIn("did not come from this page", body(response))
        self.assertEqual(self.calls, [])

    def test_absolute_request_target_does_not_replace_the_host_for_an_answer(self):
        token = self.form()
        handler = app.FellRequestHandler.__new__(app.FellRequestHandler)
        handler.path = "http://localhost:8420" + POST
        handler.command = "POST"
        handler.request_version = "HTTP/1.1"
        handler.server = SimpleNamespace(ssl_context=None, server_address=("127.0.0.1", 8420),
                                         multithread=True, multiprocess=False)
        handler.client_address = ("127.0.0.1", 8420)
        handler.connection = object()
        handler.rfile = io.BytesIO()
        for raw_host, origin, status in (
            ("localhost:9999", "http://localhost:8420", 403),
            (None, "http://localhost:8420", 403),
            ("LOCALHOST:8420", "http://localhost:8420", 403),
            ("LOCALHOST:8420", "http://LOCALHOST:8420", 200),
        ):
            with self.subTest(raw_host=raw_host, origin=origin):
                handler.headers = HTTPMessage()
                if raw_host is not None:
                    handler.headers["Host"] = raw_host
                environ = handler.make_environ()
                self.assertEqual(environ["HTTP_HOST"], "localhost:8420")
                result = self.client.post(
                    POST, headers=HOST | {"Origin": origin}, data={"token": token, "text": TEXT},
                    environ_overrides={app.RAW_HOST_HEADER: environ[app.RAW_HOST_HEADER]},
                )
                self.assertEqual(result.status_code, status)
                if raw_host in (None, "localhost:9999"):
                    self.assertEqual(result.data, b"")
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_first_token_evicted_after_200_more_forms(self):
        token = self.form()
        for _ in range(200):
            self.form()
        self.assert_form_kept(self.post(token), 403, token)
        self.assertEqual(self.calls, [])

    def test_restart_refuses_old_token_and_keeps_the_browser_cookie(self):
        token = self.form()
        restarted = ticket_app(source="home", run_answer=self.run_answer, read_ticket=self.read_ticket).test_client()
        restarted.set_cookie("fell_browser", self.client.get_cookie("fell_browser").value)
        response = self.post(token, client=restarted)
        self.assert_form_kept(response, 403, token)
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertEqual(self.calls, [])

    def test_refusal_for_missing_text_does_not_spend_token(self):
        token = self.form()
        refusal = self.post(token, text=None)
        self.assert_form_kept(refusal, 400, token, text="")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.post(token).status_code, 200)
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_an_exception_before_start_keeps_text_and_says_nothing_was_posted(self):
        token = self.form()
        with patch.object(app, "decide_and_spend", side_effect=RuntimeError):
            decision_error = self.post(token)
        self.assert_form_kept(decision_error, 500, token)
        self.assertIn("nothing was posted by this request", body(decision_error))
        self.assertEqual(self.calls, [])
        self.end = RuntimeError("Could not start")
        response = self.post(token)
        self.assert_form_kept(response, 500, token)
        self.assertIn("nothing was posted by this request", body(response))
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_an_error_after_the_script_started_is_500_and_not_known(self):
        self.end = AnswerStarted()
        token = self.form()
        response = self.post(token)
        self.assert_form_kept(response, 500, token)
        self.assertIn("not known to be posted", body(response))
        self.assertNotIn("nothing was posted", body(response))
        self.assert_form_kept(self.post(token), 403, token)
        self.assertEqual(self.calls, [(5012, TEXT)])

    def assert_refresh_uses_time_after_read(self, status):
        now = NOW
        reads = []

        def read(number):
            nonlocal now
            reads.append(number)
            value = fx.ticket_reads()[number]
            if self.calls:
                now += 5
                value["read_at"] = "2031-03-05T12:00:03Z"
                value["ticket"]["title"] = "Updated sample ticket"
            return 0, value

        client = ticket_app(lambda: now, source="home", run_answer=self.run_answer, read_ticket=read).test_client()
        token = self.form(client=client)
        reads.clear()
        response = self.post(token, client=client)
        self.assertEqual(response.status_code, status)
        self.assertEqual(reads, [5012])
        self.assertIn("Ticket <b>read at 12:00", body(response))
        self.assertIn("Updated sample ticket", body(response))

    def test_error_after_answer_uses_time_after_read(self):
        self.end = AnswerStarted()
        self.assert_refresh_uses_time_after_read(500)

    def test_successful_answer_uses_time_after_read_pin(self):
        self.assert_refresh_uses_time_after_read(200)

    def test_cross_site_post_does_not_read_even_if_the_decision_raises(self):
        token = self.form()
        headers = (("Sec-Fetch-Site", "cross-site"),)
        self.reads.clear()
        for raises, status in ((False, 403), (True, 500)):
            with self.subTest(raises=raises):
                if raises:
                    with patch.object(app, "decide_and_spend", side_effect=RuntimeError):
                        response = self.post(token, headers=headers)
                else:
                    response = self.post(token, headers=headers)
                self.assertEqual(self.reads, [])
                self.assert_form_kept(response, status, token)
                self.assertIn("opened from another site", body(response))
                self.assertIn(f'href="{PAGE}"', body(response))
        self.assertEqual(self.calls, [])

    def test_cross_site_post_keeps_the_refusal_if_its_first_render_raises(self):
        token = self.form()
        self.reads.clear()
        render_template = app.render_template
        failures = [RuntimeError("Render failed")]

        def render(*args, **kwargs):
            if failures:
                raise failures.pop()
            return render_template(*args, **kwargs)

        with patch.object(app, "decide_and_spend", side_effect=RuntimeError), \
                patch.object(app, "render_template", side_effect=render):
            response = self.post(token, headers=(("Sec-Fetch-Site", "cross-site"),))
        self.assertEqual(self.reads, [])
        self.assert_form_kept(response, 500, token)
        self.assertIn("opened from another site", body(response))
        self.assertIn(f'href="{PAGE}"', body(response))

    def assert_read_error_after_answer(self, runner, message):
        reads = []

        def read(number):
            reads.append(number)
            if len(reads) > 1:
                raise RuntimeError("Ticket read failed")
            return self.read_ticket(number)

        client = ticket_app(source="home", run_answer=runner, read_ticket=read).test_client()
        token = self.form(client=client)
        response = self.post(token, client=client)
        self.assert_form_kept(response, 500, token)
        self.assertEqual(reads, [5012, 5012])
        self.assertIn(message, body(response))

    def test_not_started_then_read_error_says_nothing_was_posted(self):
        self.end = ("not_started", None, "", "")
        self.assert_read_error_after_answer(self.run_answer, "nothing was posted by this request")

    def test_missing_runner_then_read_error_says_nothing_was_posted_pin(self):
        self.assert_read_error_after_answer(None, "nothing was posted by this request")

    def test_started_then_read_error_reports_uncertainty_pin(self):
        self.assert_read_error_after_answer(self.run_answer, "not known to be posted")

    def test_every_refusal_says_the_answer_was_not_posted(self):
        self.assertIn("Your answer was not posted.", body(self.post(None)))
        self.end = ("exited", 1, "", "The answer is blank.")
        self.assertIn("Your answer was not posted.", body(self.post(self.form())))

    def test_an_exception_after_the_run_leaves_the_token_spent(self):
        token = self.form()
        with patch.object(app, "answer_result", side_effect=RuntimeError):
            response = self.post(token)
        self.assert_form_kept(response, 500, token)
        self.assertIn("not known to be posted", body(response))
        self.assert_form_kept(self.post(token), 403, token)
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_a_bad_refresh_after_the_run_keeps_the_draft_and_reports_uncertainty(self):
        reads = iter((self.read_ticket(5012), ()))
        client = ticket_app(
            source="home", run_answer=self.run_answer, read_ticket=lambda number: next(reads),
        ).test_client()
        token = self.form(client=client)
        response = self.post(token, client=client)
        self.assert_form_kept(response, 500, token)
        self.assertIn("not known to be posted", body(response))
        self.assertIn(f'href="{URL}"', body(response))
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_a_failed_clock_after_the_run_keeps_the_draft_and_reports_uncertainty(self):
        def clock():
            if self.calls:
                raise RuntimeError("Clock unavailable")
            return NOW

        client = ticket_app(clock, source="home", run_answer=self.run_answer, read_ticket=self.read_ticket).test_client()
        token = self.form(client=client)
        with patch.object(app, "whole_seconds", return_value=NOW):
            response = self.post(token, client=client)
        self.assert_form_kept(response, 500, token)
        self.assertIn("not known to be posted", body(response))
        self.assertEqual(self.calls, [(5012, TEXT)])

    def test_transport_statuses(self):
        token = self.form()
        for method, path, kwargs, expected in (
            ("POST", "/ticket/05012/answer", {}, 404),
            ("GET", POST, {}, 405),
            ("POST", POST, {"content_type": "multipart/form-data", "data": {"text": TEXT}}, 415),
            ("POST", POST, {"content_type": "text/plain", "data": TEXT}, 415),
            ("POST", POST, {"data": b"x" * 130001, "content_type": "application/x-www-form-urlencoded"}, 413),
        ):
            with self.subTest(expected=expected, kwargs=tuple(kwargs)):
                response = self.client.open(path, method=method, headers=HOST, **kwargs)
                self.assertEqual(response.status_code, expected)
                self.assertNotIn(FORM, body(response))
        for field in ("text", "token"):
            with self.subTest(field=field):
                data = MultiDict([("text", TEXT), ("token", token), (field, "again")])
                self.assertEqual(self.client.post(POST, headers=HOST, data=data).status_code, 400)
        self.assertEqual(self.calls, [])
        for size_bytes, expected in ((129000, 200), (130000, 200)):
            with self.subTest(size_bytes=size_bytes):
                encoded = urlencode({"token": self.form(), "text": ""}).encode("ascii")
                text = b"a" * (size_bytes - len(encoded))
                response = self.client.post(
                    POST, headers=HOST, content_type="application/x-www-form-urlencoded", data=encoded + text,
                )
                self.assertEqual(response.status_code, expected)
                self.assertEqual(self.calls[-1], (5012, text.decode("ascii")))

    def test_script_refusal_is_escaped_and_keeps_the_answer(self):
        self.end = ("exited", 1, "", "<b>x</b> {{ 7*7 }}\ninternal detail")
        token = self.form()
        response = self.post(token)
        self.assert_form_kept(response, 200, token)
        self.assertIn("&lt;b&gt;x&lt;/b&gt; {{ 7*7 }}", body(response))
        self.assertNotIn("internal detail", body(response))

    def test_script_refusal_with_no_visible_error_still_explains_the_outcome(self):
        for err in ("", " \t\nsecond line"):
            with self.subTest(err=err):
                self.end = ("exited", 2, "", err)
                token = self.form()
                response = self.post(token)
                self.assert_form_kept(response, 200, token)
                self.assertIn("The answer was refused", body(response))

    def test_uncertain_runs_show_safe_links_and_keep_the_answer(self):
        for end in (
            ("exited", 4, URL, "detail"),
            ("timeout", None, "", "detail"),
            ("exited", 0, "javascript:x", ""),
        ):
            with self.subTest(end=end):
                self.end = end
                token = self.form()
                response = self.post(token)
                self.assert_form_kept(response, 200, token)
                self.assertIn("Check the ticket on GitHub before you post it again", body(response))
                self.assertEqual(f'href="{URL}"' in body(response), end[2] == URL)

    def test_a_runner_that_cannot_start_or_is_missing(self):
        self.end = ("not_started", None, "", "")
        token = self.form()
        response = self.post(token)
        self.assert_form_kept(response, 200, token)
        self.assertIn("nothing was posted", body(response))
        client = ticket_app(source="home", read_ticket=self.read_ticket).test_client()
        token = self.form(client=client)
        response = self.post(token, client=client)
        self.assert_form_kept(response, 200, token)
        self.assertIn("nothing was posted", body(response))

    def test_sample_only_shows_the_command_and_text(self):
        for settings in ({"source": "sample"}, {}):
            with self.subTest(settings=settings):
                client = ticket_app(run_answer=self.run_answer, read_ticket=self.read_ticket, **settings).test_client()
                get = client.get(PAGE, headers=HOST)
                self.assertIn("Nothing is posted on sample data", body(get))
                response = self.post(self.form_token(get), client=client)
                self.assertEqual(response.status_code, 200)
                self.assertIn("nothing was posted", body(response))
                self.assertIn("answer 5012 &lt;answer file&gt; --via fell", body(response))
                self.assertIn(TEXT, body(response))
        self.assertEqual(self.calls, [])


class AnswerRoute(unittest.TestCase):
    def test_host_refusals_are_empty_pin(self):
        client = ticket_app().test_client()
        for host in ("evil.test", "localhost:9999"):
            with self.subTest(host=host):
                result = client.post(POST, headers={"Host": host})
                self.assertEqual((result.status_code, result.data), (403, b""))

    def test_serve_ignores_bind_settings_pin(self):
        env = dict.fromkeys(("FELL_HOST", "HOST", "FELL_BIND", "BIND_ADDRESS"), "0.0.0.0")
        env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(ROOT / "sample"))
        addresses = []
        code = app.main(["serve"], env, io.StringIO(), io.StringIO(),
                        run=lambda flask_app, host, port: addresses.append((host, port)))
        self.assertEqual((code, addresses), (0, [("127.0.0.1", 8420)]))

    def test_default_app_has_the_answer_route_behind_the_token_guard(self):
        response = ticket_app().test_client().post(POST, headers=HOST, data={"text": TEXT})
        self.assertEqual(response.status_code, 403)
        self.assertIn(FORM, body(response))

    def test_command_line_form_token_is_refused_by_a_server(self):
        out, err = io.StringIO(), io.StringIO()
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample")}
        self.assertEqual(app.main(["page", "ticket", "5012"], env, out, err), 0)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(out.getvalue().count(FORM), 1)
        token = TOKEN.search(out.getvalue())[1]
        client = ticket_app().test_client()
        client.get(PAGE, headers=HOST)
        response = client.post(POST, headers=HOST, data={"token": token, "text": TEXT})
        self.assertEqual(response.status_code, 403)


class SharedTemplates(unittest.TestCase):
    def test_a_second_app_compiles_no_template(self):
        def get():
            client = ticket_app(source="home", read_ticket=sample.sample_ticket_reader(ROOT / "sample")).test_client()
            self.assertEqual(client.get(PAGE, headers=HOST).status_code, 200)

        get()
        with patch.object(Environment, "compile", autospec=True, side_effect=Environment.compile) as compiled:
            get()
        self.assertEqual(compiled.call_count, 0)
