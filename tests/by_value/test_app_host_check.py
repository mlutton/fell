"""Tests of the host check of `fell.shell.app`: a request is answered only when its `Host` header names
this machine's own address on the app's port. By the Flask test client for each path and method,
and over a real Werkzeug server for the two cases the client cannot make (an absolute-form request
target, and no `Host` header at all)."""

import logging
import socket
import threading
import unittest
from pathlib import Path
from unittest import mock

from werkzeug.serving import make_server

from fell.shell import app as shell_app
from fell.shell.app import Kept, create_app, main

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"
PORT = 8420
PATHS = ("/", "/now", "/work", "/assets/fell.css", "/assets/manrope.woff2", "/nope")
GOOD_HOSTS = (f"localhost:{PORT}", f"127.0.0.1:{PORT}", f"[::1]:{PORT}", f"LOCALHOST:{PORT}")
BAD_HOSTS = (
    "evil.example", "localhost", f"localhost:{PORT + 1}", f"localhost:{PORT}.evil.example",
    f"localhost:{PORT},evil.example", f"localhost:{PORT} ", "",
)


def sample_app(port=PORT):
    env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}
    reads, now = shell_app._read_sample(env)
    return create_app(port, Kept(reads), lambda: now)


class ByTestClient(unittest.TestCase):
    def setUp(self):
        self.client = sample_app().test_client()

    def test_a_good_host_is_never_403_on_any_path(self):
        for host in GOOD_HOSTS:
            for path in PATHS:
                with self.subTest(host=host, path=path):
                    self.assertNotEqual(self.client.get(path, headers={"Host": host}).status_code, 403)

    def test_a_bad_host_is_403_with_an_empty_body_on_any_path(self):
        for host in BAD_HOSTS:
            for path in PATHS:
                with self.subTest(host=host, path=path):
                    response = self.client.get(path, headers={"Host": host})
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.get_data(), b"")

    def test_a_request_with_no_host_header_is_403(self):
        for path in PATHS:
            with self.subTest(path=path):
                response = self.client.get(path, environ_overrides={"HTTP_HOST": None})
                self.assertEqual(response.status_code, 403)

    def test_a_missing_host_is_not_read_as_the_bind_address(self):
        # `request.host` would fall back to the server's own name and port; the header is what counts.
        environ = {"SERVER_NAME": "localhost", "SERVER_PORT": str(PORT)}
        response = self.client.get("/now", environ_base=environ, environ_overrides={"HTTP_HOST": None})
        self.assertEqual(response.status_code, 403)

    def test_every_method_with_a_bad_host_is_403(self):
        for method in ("GET", "POST", "HEAD", "OPTIONS", "PUT", "DELETE", "PATCH"):
            with self.subTest(method=method):
                response = self.client.open("/now", method=method, headers={"Host": "evil.example"})
                self.assertEqual(response.status_code, 403)

    def test_a_method_the_routes_do_not_take_is_405_with_a_good_host(self):
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            for path in ("/now", "/work", "/"):
                with self.subTest(method=method, path=path):
                    response = self.client.open(path, method=method, headers={"Host": GOOD_HOSTS[0]})
                    self.assertEqual(response.status_code, 405)

    def test_head_and_options_are_answered_as_flask_answers_them_for_a_get_route(self):
        for method in ("HEAD", "OPTIONS"):
            response = self.client.open("/now", method=method, headers={"Host": GOOD_HOSTS[0]})
            self.assertNotIn(response.status_code, (403, 405), method)

    def test_no_response_carries_a_cross_origin_header(self):
        for host in GOOD_HOSTS[:1] + BAD_HOSTS[:2]:
            for path in PATHS:
                for method in ("GET", "OPTIONS", "POST"):
                    with self.subTest(host=host, path=path, method=method):
                        response = self.client.open(path, method=method, headers={"Host": host, "Origin": "https://evil.example"})
                        self.assertNotIn("Access-Control-Allow-Origin", response.headers)

    def test_the_check_follows_the_apps_port(self):
        other = sample_app(8999).test_client()
        self.assertEqual(other.get("/now", headers={"Host": "localhost:8999"}).status_code, 200)
        self.assertEqual(other.get("/now", headers={"Host": f"localhost:{PORT}"}).status_code, 403)


class OverARealServer(unittest.TestCase):
    """What a test client cannot send: an absolute-form target and a request without `Host`."""

    def setUp(self):
        logging.getLogger("werkzeug").setLevel(logging.ERROR)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.server = make_server("127.0.0.1", self.port, sample_app(self.port), threaded=True)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.thread.join(5)
        self.server.server_close()

    def status_line(self, request):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as connection:
            connection.settimeout(5)
            connection.sendall(request.encode("ascii"))
            data = b""
            while b"\r\n" not in data:
                chunk = connection.recv(4096)
                if not chunk:
                    break
                data += chunk
        return data.split(b"\r\n", 1)[0].decode("ascii")

    def test_a_good_request_is_200(self):
        line = self.status_line(f"GET /now HTTP/1.1\r\nHost: localhost:{self.port}\r\nConnection: close\r\n\r\n")
        self.assertIn(" 200 ", line)

    def test_an_absolute_form_target_naming_another_host_is_403_whatever_the_host_header_says(self):
        line = self.status_line(
            f"GET http://evil.example/now HTTP/1.1\r\nHost: localhost:{self.port}\r\nConnection: close\r\n\r\n"
        )
        self.assertIn(" 403 ", line)

    def test_a_request_with_no_host_header_is_403(self):
        line = self.status_line("GET /now HTTP/1.0\r\n\r\n")
        self.assertIn(" 403 ", line)


class TheServerIsLocalAndPlain(unittest.TestCase):
    def serve_with(self, env):
        calls = []
        code = main(["serve"], env, mock.Mock(), mock.Mock(), run=lambda *args, **kwargs: calls.append((args, kwargs)))
        return code, calls

    def test_serve_binds_the_loopback_address_only_and_passes_nothing_else_to_the_server(self):
        code, calls = self.serve_with({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE), "FELL_PORT": "8431"})
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 1)
        (app, host, port), kwargs = calls[0]
        self.assertEqual((host, port, kwargs), ("127.0.0.1", 8431, {}))
        self.assertTrue(hasattr(app, "wsgi_app"))

    def test_the_default_port_is_8420(self):
        code, calls = self.serve_with({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)})
        self.assertEqual(calls[0][0][2], 8420)

    def test_the_app_ignores_the_environments_ask_for_a_special_mode(self):
        with mock.patch.dict("os.environ", {"FLASK_RUN_HOST": "0.0.0.0", "FLASK_RUN_PORT": "9999"}):
            code, calls = self.serve_with({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)})
        (_, host, port), _ = calls[0]
        self.assertEqual((host, port), ("127.0.0.1", 8420))

    def test_the_source_never_asks_for_a_special_mode_or_an_open_address(self):
        for path in sorted((ROOT / "fell").rglob("*.py")):
            body = path.read_text(encoding="utf-8").lower()
            for word in ("de" + "bug", "use_re" + "loader", "0.0.0.0", 'host="::"'):
                self.assertNotIn(word, body, (str(path), word))


if __name__ == "__main__":
    unittest.main()
