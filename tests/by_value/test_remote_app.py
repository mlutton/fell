"""Remote access through the Flask client: which requests get an answer, what may post one, and that
no response may be framed. The ticket reader and the answer runner only record calls."""

import re
import unittest

from fell.shell import app
from test_answer_page import COMPILED, URL
from test_ticket_page import NOW, ROOT, sample

PORT = 8420
NAME = "fell.example"
DEVICES = ("192.0.2.7", "2001:db8::7")
REMOTE = (NAME, DEVICES)
LOCAL = f"localhost:{PORT}"
TICKET = "/ticket/5012"
POST = TICKET + "/answer"
READS = ("/", "/now", "/work", "/answers", TICKET, "/assets/fell.css", "/assets/manrope.woff2")
TOKEN = re.compile(r'<input type="hidden" name="token" value="([^"]+)">')
ABSENT = object()


def headers(host=NAME, forwarded_for=DEVICES[0], proto="https", forwarded_host=NAME, funnel=None, **more):
    """The request headers of a listed forward; a value of `None` leaves the header out."""
    sent = {
        "Host": host, "X-Forwarded-For": forwarded_for, "X-Forwarded-Host": forwarded_host,
        "X-Forwarded-Proto": proto, "Tailscale-Funnel-Request": funnel,
    }
    return {name: value for name, value in (sent | more).items() if value is not None}


def plain(host, **only):
    """A request with no forwarding header but those in `only`."""
    return headers(host, forwarded_for=None, proto=None, forwarded_host=None) | only


def refused_requests():
    """(label, headers) for every refused request a client can send while remote access is on."""
    found = []
    for host in (NAME, "evil.example", "", ABSENT):
        found.append((f"not forwarded, Host {host!r}", plain("" if host is ABSENT else host), host is ABSENT))
    for name in ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Tailscale-Funnel-Request"):
        for value in ("", "https"):
            found.append((f"{name} alone {value!r}", plain(LOCAL, **{name: value}), False))
    for host in (LOCAL, f"127.0.0.1:{PORT}", f"[::1]:{PORT}", "evil.example", f"{NAME}:443"):
        found.append((f"listed forward, Host {host}", headers(host), False))
    found.append(("listed forward, no Host", headers(), True))
    for value in (None, "", "192.0.2.9", "192.0.2.", f"{DEVICES[0]},{DEVICES[1]}", f"192.0.2.9,{DEVICES[0]}"):
        found.append((f"For {value!r}", headers(forwarded_for=value), False))
    for value in (None, "", "http", "HTTPS", "https,https"):
        found.append((f"Proto {value!r}", headers(proto=value), False))
    for value in ("", "?1"):
        found.append((f"funnel {value!r}", headers(funnel=value), False))
    return found


class Harness(unittest.TestCase):
    def setUp(self):
        self.reads, self.runs = [], []

    def client(self, remote=REMOTE):
        reader = sample.sample_ticket_reader(ROOT / "sample")

        def read_ticket(number):
            self.reads.append(number)
            return reader(number)

        def run_answer(number, text):
            self.runs.append((number, text))
            return ("exited", 0, URL + "\n", "")

        flask_app = app.create_app(PORT, app.Kept(), lambda: NOW, source="home", read_ticket=read_ticket,
                                   run_answer=run_answer, **({} if remote is None else {"remote": remote}))
        flask_app.jinja_env.bytecode_cache = COMPILED
        return flask_app.test_client()

    def send(self, client, method, path, sent, no_host=False, **kwargs):
        if no_host:
            kwargs["environ_overrides"] = {"HTTP_HOST": None}
            sent = {name: value for name, value in sent.items() if name != "Host"}
        return client.open(path, method=method, headers=sent, **kwargs)

    def token(self, client, sent):
        response = client.get(TICKET, headers=sent)
        self.assertEqual(response.status_code, 200)
        tokens = TOKEN.findall(response.get_data(as_text=True))
        self.assertEqual(len(tokens), 1)
        return tokens[0]

    def post(self, client, token, sent, **more):
        return client.post(POST, data={"token": token, "text": "Keep."}, headers=sent | more)


class Refused(Harness):
    def test_a_forwarded_request_is_refused_when_remote_access_is_off(self):
        client = app.create_app(PORT, app.Kept(), lambda: NOW).test_client()
        sent = headers(LOCAL, forwarded_for="192.0.2.9", forwarded_host=LOCAL)
        for path in READS:
            with self.subTest(path=path):
                response = client.get(path, headers=sent)
                self.assertEqual((response.status_code, response.get_data()), (403, b""))

    def test_every_refused_request_gets_nothing_and_reads_and_runs_nothing(self):
        client = self.client()
        # A token and cookie that would post, so that a request let through would reach the runner.
        page = client.get(TICKET, headers=headers())
        token = TOKEN.findall(page.get_data(as_text=True))[0]
        cookie = page.headers["Set-Cookie"].split(";")[0]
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
        client = self.client(remote=None)
        for sent in (headers(), headers(LOCAL)):
            for method, path in [("GET", path) for path in READS] + [("POST", POST)]:
                with self.subTest(host=sent["Host"], method=method, path=path):
                    response = client.open(path, method=method, headers=sent)
                    self.assertEqual((response.status_code, response.get_data()), (403, b""))
        self.assertEqual((self.reads, self.runs), ([], []))


class Admitted(Harness):
    def test_a_listed_device_reads_every_route(self):
        client = self.client()
        for device in DEVICES:
            for host in (NAME, NAME.upper()):
                for path in READS:
                    with self.subTest(device=device, host=host, path=path):
                        response = client.get(path, headers=headers(host, forwarded_for=device))
                        self.assertNotEqual(response.status_code, 403)

    def test_a_listed_device_posts_only_from_the_https_page(self):
        client = self.client()
        token = self.token(client, headers())
        for origin, site in (
            (f"http://{NAME}", "same-origin"), ("https://evil.example", "same-origin"),
            (f"https://{NAME}", "cross-site"),
        ):
            with self.subTest(origin=origin, site=site):
                response = self.post(client, token, headers(), Origin=origin, **{"Sec-Fetch-Site": site})
                self.assertEqual(response.status_code, 403)
                self.assertEqual(self.runs, [])
        response = self.post(client, token, headers(), Origin=f"https://{NAME}", **{"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.runs, [(5012, "Keep.")])

    def test_a_local_page_still_posts_only_from_an_http_origin(self):
        client = self.client()
        token = self.token(client, {"Host": LOCAL})
        response = self.post(client, token, {"Host": LOCAL}, Origin=f"https://{LOCAL}")
        self.assertEqual((response.status_code, self.runs), (403, []))
        response = self.post(client, token, {"Host": LOCAL}, Origin=f"http://{LOCAL}")
        self.assertEqual((response.status_code, self.runs), (200, [(5012, "Keep.")]))


class Framing(Harness):
    def test_every_response_refuses_framing(self):
        client = self.client(remote=None)
        responses = [(path, client.get(path, headers={"Host": LOCAL}))
                     for path in ("/now", TICKET, "/assets/fell.css", "/assets/manrope.woff2", "/")]
        responses.append(("a 403", client.get("/now", headers={"Host": "evil.example"})))
        responses.append(("a 404", client.get("/nope", headers={"Host": LOCAL})))
        for label, response in responses:
            with self.subTest(response=label):
                self.assertEqual(response.headers.get("Content-Security-Policy"), "frame-ancestors 'none'")

    def test_a_page_read_by_a_listed_device_refuses_framing_too(self):
        response = self.client().get("/now", headers=headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("Content-Security-Policy"), "frame-ancestors 'none'")


if __name__ == "__main__":
    unittest.main()
