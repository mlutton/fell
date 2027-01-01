"""Posts require a secret in home mode. Sample posts pin existing behaviour."""

import inspect
import io
import re
import secrets
import unittest
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlencode

from fell.core import access
from fell.shell import app as shell
from fell.shell.app import RAW_HOST_HEADER, FellRequestHandler, Kept, create_app

HOST = "localhost:8420"
ORIGIN = f"http://{HOST}"
HEADERS = {"Host": HOST, "Origin": ORIGIN}
FORM = "application/x-www-form-urlencoded"
TICKET = "/ticket/5012"
ANSWER = TICKET + "/answer"
RECHECK = "/now/recheck"
KEY = "/key"


class CoreTests(unittest.TestCase):
    """These tests error on the base because the new decision names do not exist."""

    def test_secret_file(self):
        for data, valid in (
            (b"a" * 24, True), (b"-_Z0" * 32 + b"\r\n", True), (b"a" * 24 + b"\n", True),
            (b"a" * 23, False), (b"a" * 129, False), (b"", False), (b"a" * 24 + b"\n\n", False),
            (b"a" * 24 + b" ", False), (b"a" * 24 + "é".encode(), False), (b"a" * 24 + b"\xff", False),
        ):
            with self.subTest(data=data):
                value, problem = access.secret_from_bytes(data)
                if valid:
                    self.assertEqual(value, data.decode().rstrip("\r\n"))
                    self.assertIsNone(problem)
                else:
                    self.assertIsNone(value)
                    self.assertIn("FELL_SECRET_FILE", problem)
                    self.assertEqual(len(problem.splitlines()), 1)
                    if data:
                        self.assertNotIn(repr(data), problem)
                        self.assertNotIn(data.decode(errors="replace"), problem)

    def test_post_decision(self):
        held = secrets.token_urlsafe(24)
        for source, secret, given, expected in (
            ("sample", None, None, True), ("home", None, None, False),
            ("home", None, "", False), ("home", None, held, False),
            ("home", held, None, False), ("home", held, "wrong", False),
            ("home", held, held[:-1], False), ("home", held, held + "a", False),
            ("home", held, "é", False), ("home", held, "\ud800", False),
            ("home", held, held, True), ("other", held, held, False),
        ):
            with self.subTest(source=source, given=given):
                self.assertIs(access.post_allowed(source, secret, given), expected)

    def test_which_requests_need_the_secret(self):
        for method, endpoint, expected in (
            ("POST", "ticket_answer", True), ("POST", "now_recheck", True), ("POST", "a_new_route", True),
            ("POST", "give_key", False), ("POST", None, False), ("GET", "ticket_page", False),
        ):
            with self.subTest(method=method, endpoint=endpoint):
                self.assertIs(access.needs_secret(method, endpoint), expected)

    def test_refusal_lines(self):
        held = secrets.token_urlsafe(24)
        for secret, form, refusal in (
            (held, access.WRONG_SECRET, f"{access.WRONG_SECRET} The secret is given at /key."),
            (None, access.NO_SECRET, access.NO_SECRET),
        ):
            with self.subTest(held=secret is not None):
                self.assertEqual(access.form_notice(secret), form)
                self.assertEqual(access.refusal_line(secret), refusal)

    def test_typed_secret(self):
        typed_secret = getattr(access, "typed_secret", None)
        self.assertIsNotNone(typed_secret)
        for blank in (" ", "\t", "\r", "\n", "\r\n"):
            for given, expected in (
                (f"{blank}abc", "abc"), (f"abc{blank}", "abc"), (f"{blank}abc{blank}", "abc"),
                (f"ab{blank}c", f"ab{blank}c"), (blank, ""),
            ):
                with self.subTest(given=given):
                    self.assertEqual(typed_secret(given), expected)
        for given, expected in (
            ("\u00a0abc\u00a0", "\u00a0abc\u00a0"), ("\u000babc\u000b", "\u000babc\u000b"),
            (" \t\r\n", ""), ("", ""), (None, None), (b"x", None),
        ):
            with self.subTest(given=given):
                self.assertEqual(typed_secret(given), expected)

    def test_origin_decision(self):
        for origins, sites, host, required, expected in (
            ((), (), HOST, False, True), ((), (), HOST, True, False),
            ((ORIGIN,), (), HOST, True, True), ((ORIGIN,), ("same-origin",), HOST, True, True),
            ((ORIGIN, ORIGIN), (), HOST, False, False), (("http://other.example",), (), HOST, False, False),
            ((ORIGIN,), ("none",), HOST, True, False), ((ORIGIN,), ("cross-site",), HOST, True, False),
            ((ORIGIN,), ("same-origin", "same-origin"), HOST, True, False),
            ((ORIGIN,), (), None, True, False), ((), (), "", False, False),
        ):
            with self.subTest(origins=origins, sites=sites, host=host, required=required):
                self.assertIs(access.from_page(origins, sites, host, origin_required=required), expected)


class RequestTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_urlsafe(24)
        self.calls = []

    def build(self, *, source="home", held=True, remote=None):
        def read_ticket(number):
            self.calls.append(("ticket", number))
            return 1, None

        def run_answer(number, text):
            self.calls.append(("answer", number, text))
            return "exited", 0, "https://github.com/example/project/issues/5012\n", ""

        def recheck():
            self.calls.append(("recheck",))
            return True

        options = {"secret": self.secret if held else None} if "secret" in inspect.signature(create_app).parameters else {}
        return create_app(8420, Kept(), lambda: 0, source=source, read_ticket=read_ticket,
                          run_answer=run_answer, recheck=recheck, remote=remote, **options)

    def refuse(self, response, message):
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.mimetype, "text/plain")
        self.assertEqual(len(response.get_data(as_text=True).splitlines()), 1)
        self.assertIn(message, response.get_data(as_text=True))
        self.assertNotIn(self.secret, response.get_data(as_text=True))
        self.assertNotIn(self.secret, str(response.headers))

    def answer_form(self, client, *, key=""):
        response = client.get(TICKET, headers={"Host": HOST, "Cookie": key})
        token = re.search(r'name="token" value="([^"]+)"', response.get_data(as_text=True)).group(1)
        browser = next(value.split(";", 1)[0] for value in response.headers.getlist("Set-Cookie")
                       if value.startswith("fell_browser="))
        self.calls.clear()
        return {"token": token, "text": "Keep."}, browser

    def test_answer_requires_secret_before_reading_or_spending(self):
        client = self.build().test_client(use_cookies=False)
        right = f"fell_key={self.secret}"
        data, browser = self.answer_form(client, key=right)
        for key in ("", "fell_key=wrong", f"{right}; fell_key=wrong", f"fell_key=wrong; {right}"):
            with self.subTest(key=key):
                response = client.post(ANSWER, data=data, headers=HEADERS | {"Cookie": f"{browser}; {key}"})
                self.refuse(response, "The secret is given at /key.")
                self.assertEqual(self.calls, [])
        for body, content_type in (("text", "text/plain"), ("x" * 130001, FORM)):
            self.refuse(client.post(ANSWER, data=body, content_type=content_type, headers=HEADERS), "/key")
            self.assertEqual(self.calls, [])
        response = client.post(ANSWER, data=data, headers=HEADERS | {"Cookie": f"{browser}; {right}"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.calls, [("answer", 5012, "Keep."), ("ticket", 5012)])

    def test_refused_posts_leave_the_body_unread(self):
        client = self.build().test_client(use_cookies=False)
        for route in (ANSWER, RECHECK):
            with self.subTest(route=route):
                stream = io.BytesIO(b"text=Keep")
                response = client.post(route, content_type=FORM, headers=HEADERS,
                                       environ_overrides={"wsgi.input": stream, "CONTENT_LENGTH": "9"})
                self.refuse(response, "/key")
                self.assertEqual(stream.tell(), 0)
                self.assertEqual(self.calls, [])

    def test_recheck_requires_one_right_secret(self):
        client = self.build().test_client(use_cookies=False)
        right = f"fell_key={self.secret}"
        for cookie in ("", "fell_key=wrong", f"{right}; {right}"):
            with self.subTest(cookie=cookie):
                self.refuse(client.post(RECHECK, data="", content_type=FORM,
                                        headers=HEADERS | {"Cookie": cookie}), "The secret is given at /key.")
                self.assertEqual(self.calls, [])
        self.assertEqual(client.post(RECHECK, data="", content_type=FORM,
                                     headers=HEADERS | {"Cookie": right}).status_code, 200)
        self.assertEqual(self.calls, [("recheck",)])

    def test_posts_without_a_held_secret(self):
        client = self.build(held=False).test_client()
        for route in (ANSWER, RECHECK, KEY):
            with self.subTest(route=route):
                self.refuse(client.post(route, headers=HEADERS, data={"secret": self.secret}), "Fell holds no secret")
                self.assertEqual(self.calls, [])

    def test_key_field_and_cookie(self):
        client = self.build().test_client(use_cookies=False)
        page = client.get(KEY, headers=HEADERS)
        for text in ('method="post"', 'action="/key"', 'type="password"', 'name="secret"'):
            self.assertIn(text, page.get_data(as_text=True))
        for headers in (HEADERS, HEADERS | {"Sec-Fetch-Site": "same-origin"}):
            with self.subTest(headers=headers):
                response = client.post(KEY, data={"secret": self.secret}, headers=headers)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers["Location"], "/now")
                parts = response.headers["Set-Cookie"].split("; ")
                self.assertEqual(parts[0], f"fell_key={self.secret}")
                self.assertEqual({part for part in parts[1:] if not part.startswith("Expires=")},
                                 {"HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=31536000"})
                self.assertNotIn(self.secret, response.get_data(as_text=True))
                self.assertNotIn(self.secret, str([pair for pair in response.headers if pair[0] != "Set-Cookie"]))

    def test_key_form_ignores_blanks_around_the_secret(self):
        client = self.build().test_client(use_cookies=False)
        for given in (f" {self.secret}", f"{self.secret}\n", f"{self.secret}\r\n", f"\t{self.secret} \r\n"):
            with self.subTest(given=given.replace(self.secret, "<secret>")):
                response = client.post(KEY, data={"secret": given}, headers=HEADERS)
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers["Set-Cookie"].split("; ")[0], f"fell_key={self.secret}")

    def test_key_form_still_refuses_other_differences(self):
        """Pins existing behaviour: these are refused before and after the form ignores blanks around."""
        client = self.build().test_client(use_cookies=False)
        for given in (f"{self.secret[:12]} {self.secret[12:]}", " \t\r\n", " wrong\n", f"{self.secret}\u00a0"):
            with self.subTest(given=given.replace(self.secret, "<secret>")):
                response = client.post(KEY, data={"secret": given}, headers=HEADERS)
                self.refuse(response, "secret")
                self.assertNotIn("Set-Cookie", response.headers)

    def test_cookie_stays_exact(self):
        """Pins existing behaviour: a cookie with a blank after the secret is not the secret."""
        client = self.build().test_client(use_cookies=False)
        for cookie, admitted in ((f"fell_key={self.secret}", True), (f'fell_key="{self.secret} "', False)):
            with self.subTest(admitted=admitted):
                page = client.get("/now", headers=HEADERS | {"Cookie": cookie})
                self.assertEqual(f'action="{RECHECK}"' in page.get_data(as_text=True), admitted)
        self.refuse(client.post(RECHECK, data="", content_type=FORM,
                                headers=HEADERS | {"Cookie": f'fell_key="{self.secret} "'}), "/key")
        self.assertEqual(self.calls, [])

    def test_key_body_size_boundary(self):
        client = self.build().test_client(use_cookies=False)
        good = urlencode({"secret": self.secret})
        for length, status in ((1024, 303), (1025, 413)):
            for streamed in (False, True):
                with self.subTest(length=length, streamed=streamed):
                    body = good.ljust(length, "&").encode("ascii")
                    options = {}
                    if streamed:
                        options = {"CONTENT_LENGTH": "", "HTTP_TRANSFER_ENCODING": "chunked",
                                   "wsgi.input_terminated": True}
                    response = client.post(KEY, headers=HEADERS, data=body, content_type=FORM,
                                           environ_overrides=options)
                    self.assertEqual(response.status_code, status)
                    self.assertEqual("Set-Cookie" in response.headers, status == 303)

    def test_key_refusals(self):
        client = self.build().test_client(use_cookies=False)
        good = urlencode({"secret": self.secret})
        for headers, data, mimetype, status, raw_host in (
            ({"Host": HOST}, good, FORM, 403, HOST),
            (HEADERS | {"Origin": "http://other.example"}, good, FORM, 403, HOST),
            (HEADERS | {"Origin": f"{ORIGIN},{ORIGIN}"}, good, FORM, 403, HOST),
            (HEADERS | {"Sec-Fetch-Site": "cross-site"}, good, FORM, 403, HOST),
            (HEADERS | {"Sec-Fetch-Site": "same-origin,same-origin"}, good, FORM, 403, HOST),
            (HEADERS, good, "text/plain", 415, HOST),
            (HEADERS, good.ljust(1025, "&"), FORM, 413, HOST),
            (HEADERS, "", FORM, 403, HOST),
            (HEADERS, "secret=wrong", FORM, 403, HOST),
            (HEADERS, f"{good}&{good}", FORM, 403, HOST),
            (HEADERS | {"Host": "other.example"}, good, FORM, 403, HOST),
            (HEADERS, good, FORM, 403, "other.example"),
        ):
            with self.subTest(headers=headers, status=status, raw_host=raw_host):
                response = client.post(KEY, headers=headers, data=data, content_type=mimetype,
                                       environ_overrides={RAW_HOST_HEADER: raw_host})
                self.assertEqual(response.status_code, status)
                self.assertNotIn("Set-Cookie", response.headers)
                if headers["Host"] != HOST or raw_host != HOST:
                    self.assertEqual(response.data, b"")
                elif status == 403:
                    self.refuse(response, "secret")

    def test_key_remote_and_query(self):
        host = "fell.example"
        client = self.build(remote=access.remote_of({"FELL_REMOTE_HOST": host})[0]).test_client(use_cookies=False)
        forwarded = {"Host": host, "Origin": f"http://{host}", "X-Forwarded-For": "192.0.2.1"}
        response = client.post(KEY, headers=forwarded, data={"secret": self.secret})
        self.assertEqual(response.status_code, 303)
        self.assertIn("Set-Cookie", response.headers)
        query = f"{KEY}?secret={self.secret}"
        page = client.get(query, headers=HEADERS)
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("Set-Cookie", page.headers)
        self.assertNotIn(self.secret, page.get_data(as_text=True))
        response = client.post(query, headers=HEADERS, data="", content_type=FORM)
        self.refuse(response, "secret")
        self.assertNotIn("Set-Cookie", response.headers)

    def test_key_unavailable(self):
        for source, held, line in (("sample", True, "Sample mode"), ("home", False, "Fell holds no secret")):
            with self.subTest(source=source):
                client = self.build(source=source, held=held).test_client()
                page = client.get(KEY, headers=HEADERS)
                self.assertEqual(page.status_code, 200)
                self.assertIn(line, page.get_data(as_text=True))
                self.assertNotIn('name="secret"', page.get_data(as_text=True))
                response = client.post(KEY, headers=HEADERS, data={"secret": self.secret})
                self.refuse(response, line)
                self.assertNotIn("Set-Cookie", response.headers)

    def test_each_post_rule_requires_a_secret(self):
        app = self.build()
        client = app.test_client(use_cookies=False)
        data, browser = self.answer_form(client, key=f"fell_key={self.secret}")
        requests = {ANSWER: (data, browser), RECHECK: ("", "")}
        rules = [rule for rule in app.url_map.iter_rules() if "POST" in rule.methods and rule.rule != KEY]
        self.assertTrue(rules)
        for rule in rules:
            with self.subTest(rule=rule.rule):
                path = rule.rule.replace("<number>", "5012")
                self.assertIn(path, requests)
                fields, cookie = requests[path]
                response = client.post(path, data=fields, content_type=FORM, headers=HEADERS | {"Cookie": cookie})
                self.refuse(response, "/key")
                self.assertEqual(self.calls, [])

    def test_pages_show_forms_only_with_the_secret(self):
        for held, key, shows_form in (
            (True, "", False), (True, "fell_key=wrong", False),
            (True, f"fell_key={self.secret}; fell_key=wrong", False),
            (True, f"fell_key={self.secret}", True), (False, "", False),
        ):
            client = self.build(held=held).test_client(use_cookies=False)
            for path, action in ((TICKET, ANSWER), ("/now", RECHECK)):
                with self.subTest(held=held, key=key, path=path):
                    page = client.get(path, headers=HEADERS | {"Cookie": key})
                    html = page.get_data(as_text=True)
                    self.assertEqual(f'action="{action}"' in html, shows_form)
                    if not shows_form:
                        self.assertIn('href="/key"' if held else "Fell holds no secret", html)
        client = self.build().test_client(use_cookies=False)
        for key in ("", f"fell_key={self.secret}"):
            for path in ("/now", "/work", "/answers", TICKET, KEY):
                with self.subTest(key=bool(key), path=path):
                    page = client.get(path, headers=HEADERS | {"Cookie": key})
                    self.assertEqual(page.status_code, 200)
                    self.assertNotIn(self.secret, page.get_data(as_text=True))
                    self.assertNotIn(self.secret, str(page.headers))

    def test_a_fault_in_the_secret_check_runs_nothing(self):
        flask_app = self.build()
        flask_app.logger.disabled = True
        client = flask_app.test_client(use_cookies=False)
        with mock.patch.object(shell, "post_allowed", side_effect=RuntimeError("fault"), create=True):
            for route in (ANSWER, RECHECK):
                with self.subTest(route=route):
                    response = client.post(route, data="", content_type=FORM, headers=HEADERS)
                    self.assertEqual(response.status_code, 500)
                    self.assertEqual(self.calls, [])

    def test_sample_posts_pin_existing_behaviour(self):
        client = self.build(source="sample", held=False).test_client(use_cookies=False)
        data, browser = self.answer_form(client)
        response = client.post(ANSWER, data=data, headers=HEADERS | {"Cookie": browser})
        self.assertEqual(response.status_code, 200)
        self.assertIn("This is sample data", response.get_data(as_text=True))
        self.assertEqual(client.post(RECHECK, data="", content_type=FORM, headers=HEADERS).status_code, 200)
        self.assertEqual(self.calls, [("ticket", 5012), ("recheck",)])


class RequestLineTests(unittest.TestCase):
    def test_invalid_request_does_not_echo_the_secret(self):
        secret = secrets.token_urlsafe(24)
        for target in (f"GET /key?secret={secret} extra HTTP/1.1", f"GET /key?secret={secret} HTTP/bad"):
            with self.subTest(target=target):
                logs = []
                handler = FellRequestHandler.__new__(FellRequestHandler)
                handler.client_address = ("127.0.0.1", 8420)
                handler.server = SimpleNamespace()
                handler.log = lambda level, message, *values: logs.append(message % values)
                handler.raw_requestline = (target + "\r\n").encode("ascii")
                handler.rfile = io.BytesIO()
                handler.wfile = io.BytesIO()
                self.assertFalse(handler.parse_request())
                self.assertTrue(logs)
                self.assertNotIn(secret, "\n".join(logs))
                self.assertNotIn(secret.encode("ascii"), handler.wfile.getvalue())
