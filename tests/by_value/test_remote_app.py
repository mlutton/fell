"""Remote access through the Flask client: which requests get an answer, what may post one, and that
no response may be framed. The ticket reader and the answer runner only record calls. The tests of
refused requests pin refusals."""

import re
import secrets
import unittest

from fell.shell import app
from test_answer_page import COMPILED, URL
from test_ticket_page import NOW, ROOT, sample

PORT = 8420
NAME = "fell.example:8430"
FOR = "192.0.2.7"
LOCAL = f"localhost:{PORT}"
TICKET = "/ticket/5012"
POST = TICKET + "/answer"
READS = ("/", "/now", "/work", "/answers", TICKET, "/assets/fell.css", "/assets/manrope.woff2")
TOKEN = re.compile(r'<input type="hidden" name="token" value="([^"]+)">')
ABSENT = object()


def headers(host=NAME, forwarded_for=FOR, proto=None, forwarded_host=NAME, funnel=None, **more):
    """The request headers of a plain-HTTP forward; a value of `None` leaves the header out."""
    sent = {
        "Host": host, "X-Forwarded-For": forwarded_for, "X-Forwarded-Host": forwarded_host,
        "X-Forwarded-Proto": proto, "Tailscale-Funnel-Request": funnel,
    }
    return {name: value for name, value in (sent | more).items() if value is not None}


def plain(host, **only):
    """A request with no forwarding header but those in `only`."""
    return headers(host, forwarded_for=None, forwarded_host=None) | only


def refused_requests():
    """(label, headers, no Host) for the refused requests a client can send while remote access is on."""
    found = []
    for host in (NAME, "evil.example", "", ABSENT):
        found.append((f"not forwarded, Host {host!r}", plain("" if host is ABSENT else host), host is ABSENT))
    for name in ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Tailscale-Funnel-Request"):
        for value in ("", FOR):
            found.append((f"{name} alone {value!r}", plain(LOCAL, **{name: value}), False))
    for host in (LOCAL, f"127.0.0.1:{PORT}", f"[::1]:{PORT}", "evil.example", "fell.example", "fell.example:443",
                 "fell.example.:8430", "fell:8430"):
        found.append((f"forward, Host {host}", headers(host), False))
    found.append(("forward, no Host", headers(), True))
    for value in (None, "", f"{FOR},{FOR}", f"192.0.2.9, {FOR}"):
        found.append((f"For {value!r}", headers(forwarded_for=value), False))
    for value in ("", "http", "https"):
        found.append((f"Proto {value!r}", headers(proto=value), False))
    for value in ("", "?1"):
        found.append((f"funnel {value!r}", headers(funnel=value), False))
    return found


class Harness(unittest.TestCase):
    def setUp(self):
        self.reads, self.runs = [], []
        self.secret = secrets.token_urlsafe(24)

    def client(self, remote=NAME):
        reader = sample.sample_ticket_reader(ROOT / "sample")

        def read_ticket(number):
            self.reads.append(number)
            return reader(number)

        def run_answer(number, text):
            self.runs.append((number, text))
            return ("exited", 0, URL + "\n", "")

        flask_app = app.create_app(PORT, app.Kept(), lambda: NOW, source="home", read_ticket=read_ticket,
                                   run_answer=run_answer, secret=self.secret, **({} if remote is None else {"remote": remote}))
        flask_app.jinja_env.bytecode_cache = COMPILED
        return flask_app.test_client(use_cookies=False)

    def send(self, client, method, path, sent, no_host=False, **kwargs):
        if no_host:
            kwargs["environ_overrides"] = {"HTTP_HOST": None}
            sent = {name: value for name, value in sent.items() if name != "Host"}
        return client.open(path, method=method, headers=sent, **kwargs)

    def page(self, client, sent):
        """(token, the cookie as a request sends it, the Set-Cookie line) of one read of the ticket."""
        response = client.get(TICKET, headers=sent | {"Cookie": f"fell_key={self.secret}"})
        self.assertEqual(response.status_code, 200)
        tokens = TOKEN.findall(response.get_data(as_text=True))
        self.assertEqual(len(tokens), 1)
        line = response.headers["Set-Cookie"]
        return tokens[0], line.split(";")[0], line

    def post(self, client, token, sent, **more):
        sent = sent | more
        cookies = [sent["Cookie"]] if "Cookie" in sent else []
        cookies.append(f"fell_key={self.secret}")
        return client.post(POST, data={"token": token, "text": "Keep."},
                           headers=sent | {"Cookie": "; ".join(cookies)})


class Refused(Harness):
    def test_every_refused_request_gets_nothing_and_reads_and_runs_nothing(self):
        """Pins refusals."""
        client = self.client()
        # A token and cookie that would post, so that a request let through would reach the runner.
        token, cookie, _ = self.page(client, headers())
        self.reads.clear()
        for label, sent, no_host in refused_requests():
            for path in READS:
                with self.subTest(request=label, path=path):
                    response = self.send(client, "GET", path, sent, no_host)
                    self.assertEqual((response.status_code, response.get_data()), (403, b""))
            with self.subTest(request=label, path=POST):
                response = self.send(client, "POST", POST, sent | {"Cookie": cookie}, no_host,
                                     data={"token": token, "text": "y"})
                self.assertEqual((response.status_code, response.get_data()), (403, b""))
        self.assertEqual((self.reads, self.runs), ([], []))

    def test_no_forwarded_request_is_admitted_with_remote_access_off(self):
        """Pins a refusal the old code gave too."""
        client = self.client(remote=None)
        for sent in (headers(), headers(LOCAL), headers(LOCAL, forwarded_host=LOCAL)):
            for method, path in [("GET", path) for path in READS] + [("POST", POST)]:
                with self.subTest(host=sent["Host"], method=method, path=path):
                    response = client.open(path, method=method, headers=sent)
                    self.assertEqual((response.status_code, response.get_data()), (403, b""))
        self.assertEqual((self.reads, self.runs), ([], []))


class Admitted(Harness):
    def test_a_forward_from_any_address_reads_every_route(self):
        client = self.client()
        for address in (FOR, "198.51.100.200", "2001:db8::7"):
            for host in (NAME, NAME.upper()):
                for path in READS:
                    with self.subTest(address=address, host=host, path=path):
                        response = client.get(path, headers=headers(host, forwarded_for=address))
                        self.assertNotEqual(response.status_code, 403)

    def test_a_forwarded_page_posts_only_with_its_token_cookie_and_http_origin(self):
        client = self.client()
        token, cookie, _ = self.page(client, headers())
        good = {"Origin": f"http://{NAME}", "Cookie": cookie}
        for label, sent_token, sent in (
            ("https origin", token, good | {"Origin": f"https://{NAME}"}),
            ("origin without the port", token, good | {"Origin": "http://fell.example"}),
            ("another origin", token, good | {"Origin": "http://evil.example"}),
            ("null origin", token, good | {"Origin": "null"}),
            ("no cookie", token, {"Origin": good["Origin"]}),
            ("a token never issued", "never issued", good),
        ):
            with self.subTest(label):
                response = self.post(client, sent_token, headers(), **sent)
                self.assertEqual((response.status_code, self.runs), (403, []))
        response = self.post(client, token, headers(), **good)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.runs, [(5012, "Keep.")])

    def test_the_cookie_has_no_secure_flag_so_a_browser_returns_it_over_http(self):
        line = self.page(self.client(), headers())[2]
        flags = [part.strip().lower() for part in line.split(";")[1:]]
        self.assertIn("samesite=strict", flags)
        self.assertNotIn("secure", flags)

    def test_a_local_page_still_posts_only_from_an_http_origin(self):
        """Pins unchanged behaviour."""
        client = self.client()
        token, cookie, _ = self.page(client, {"Host": LOCAL})
        response = self.post(client, token, {"Host": LOCAL}, Origin=f"https://{LOCAL}", Cookie=cookie)
        self.assertEqual((response.status_code, self.runs), (403, []))
        response = self.post(client, token, {"Host": LOCAL}, Origin=f"http://{LOCAL}", Cookie=cookie)
        self.assertEqual((response.status_code, self.runs), (200, [(5012, "Keep.")]))


class Framing(Harness):
    def test_every_response_refuses_framing(self):
        """Pins unchanged behaviour."""
        client = self.client(remote=None)
        responses = [(path, client.get(path, headers={"Host": LOCAL}))
                     for path in ("/now", TICKET, "/assets/fell.css", "/assets/manrope.woff2", "/")]
        responses.append(("a 403", client.get("/now", headers={"Host": "evil.example"})))
        responses.append(("a 404", client.get("/nope", headers={"Host": LOCAL})))
        for label, response in responses:
            with self.subTest(response=label):
                self.assertEqual(response.headers.get("Content-Security-Policy"), "frame-ancestors 'none'")

    def test_a_forwarded_page_refuses_framing_too(self):
        response = self.client().get("/now", headers=headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Content-Security-Policy"), "frame-ancestors 'none'")


if __name__ == "__main__":
    unittest.main()
