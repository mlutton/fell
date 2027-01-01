"""The post secret setting through the command line and a test server."""

import contextlib
import http.client
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode

from fell.core import environment

ROOT = Path(__file__).resolve().parents[2]
COMMAND = [sys.executable, "-B", "-m", "fell.shell.app"]
TICKET = "/ticket/5012"
LIMIT = 5


class SecretStart(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "post-secret"
        self.secret = secrets.token_urlsafe(24)
        self.runs = self.folder / "answers"
        self.env = {name: value for name, value in environment.git_environment(os.environ, os.devnull).items()
                    if not name.startswith("FELL_")}
        self.env.update(FELL_SOURCE="home", FELL_HOME_CHECKOUT=str(self.folder), FELL_STATE_DIR=str(self.folder))
        scripts = self.folder / "scripts"
        scripts.mkdir()
        self.env["PATH"] = str(scripts)
        for name in ("git", "work-status", "plan-view", "ticket-view", "answer"):
            command = scripts / name
            body = 'raise SystemExit(1)\n'
            if name == "answer":
                body = ('from pathlib import Path\n'
                        'with Path("answers").open("a") as stream:\n'
                        '    print("posted", file=stream)\n'
                        'print("https://github.com/sample-org/sample-home/issues/5012#comment")\n')
            command.write_text(f"#!{sys.executable} -B\n{body}", encoding="utf-8")
            command.chmod(0o700)

    def cli(self, args, env):
        return subprocess.run(COMMAND + args, cwd=ROOT, env=env, capture_output=True, text=True,
                              timeout=LIMIT, check=False)

    @contextlib.contextmanager
    def serving(self, env):
        port = 8430
        while port == 8430:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
        with subprocess.Popen(COMMAND + ["serve"], cwd=ROOT, env=env | {"FELL_PORT": str(port)},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
            try:
                deadline = time.monotonic() + LIMIT
                while True:
                    try:
                        socket.create_connection(("127.0.0.1", port), timeout=1).close()
                        break
                    except OSError:
                        if time.monotonic() >= deadline or server.poll() is not None:
                            raise
                        time.sleep(0.025)
                yield port, server
            finally:
                server.terminate()
                try:
                    server.communicate(timeout=LIMIT)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.communicate()

    def request(self, port, method, path, *, cookie="", data=None, host=None):
        address = f"127.0.0.1:{port}"
        headers = {"Host": host if host is not None else address, "Origin": f"http://{address}", "Cookie": cookie}
        body = None
        if data is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            body = urlencode(data)
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", port, timeout=LIMIT)) as connection:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, response.read().decode(), response.headers

    def without_file(self):
        missing = self.folder / "missing"
        broken = self.folder / "broken"
        broken.symlink_to(missing)
        for value in (None, "", str(missing), str(broken)):
            yield self.env if value is None else self.env | {"FELL_SECRET_FILE": value}

    def test_no_file_leaves_reads_up_and_posts_refused(self):
        for env in self.without_file():
            with self.subTest(setting=env.get("FELL_SECRET_FILE")):
                with self.serving(env) as (port, server):
                    status, body, headers = self.request(port, "POST", "/now/recheck", data={})
                    self.assertEqual(status, 403)
                    self.assertEqual(headers.get_content_type(), "text/plain")
                    self.assertEqual(len(body.splitlines()), 1)
                    self.assertIn("Fell holds no secret", body)
                    server.terminate()
                    _, err = server.communicate(timeout=LIMIT)
                    notices = [line for line in err.splitlines() if line.startswith("fell:")]
                    self.assertEqual(len(notices), 1)
                    self.assertIn("Posts are refused", notices[0])

    def test_page_without_a_file_shows_the_refusal_without_a_warning(self):
        for env in self.without_file():
            with self.subTest(setting=env.get("FELL_SECRET_FILE")):
                page = self.cli(["page", "now"], env)
                self.assertEqual((page.returncode, page.stderr), (0, ""))
                self.assertIn("Fell holds no secret", page.stdout)

    def test_bad_file_setting_refuses_both_commands(self):
        self.file.write_text(self.secret + "!", encoding="ascii")
        empty = self.folder / "empty"
        empty.touch()
        fifo = self.folder / "fifo"
        os.mkfifo(fifo)
        unreadable = self.folder / "unreadable"
        unreadable.write_text(self.secret, encoding="ascii")
        unreadable.chmod(0)
        blocked = self.folder / "blocked"
        blocked.mkdir()
        inside = blocked / "post-secret"
        inside.write_text(self.secret, encoding="ascii")
        blocked.chmod(0)
        self.addCleanup(blocked.chmod, 0o700)
        values = ["relative", self.folder, fifo, empty, self.file, self.file / "child"]
        if os.geteuid() != 0:
            values += [unreadable, inside]
        for value in values:
            with self.subTest(value=value):
                for args in (["page", "now"], ["serve"]):
                    result = self.cli(args, self.env | {"FELL_SECRET_FILE": str(value)})
                    self.assertEqual((result.returncode, result.stdout), (1, ""), args)
                    self.assertEqual(len(result.stderr.splitlines()), 1)
                    self.assertIn("FELL_SECRET_FILE", result.stderr)
                    self.assertNotIn(self.secret, result.stderr)

    def test_file_is_read_once_and_its_secret_is_absent_from_logs(self):
        self.file.write_text(self.secret + "\n", encoding="ascii")
        env = self.env | {"FELL_SECRET_FILE": str(self.file)}
        replacement = secrets.token_urlsafe(24)
        with self.serving(env) as (port, server):
            self.file.write_text(replacement, encoding="ascii")
            status, _, headers = self.request(port, "POST", "/key", data={"secret": replacement})
            self.assertEqual(status, 403)
            self.assertIsNone(headers.get("Set-Cookie"))
            status, _, headers = self.request(port, "POST", "/key", data={"secret": self.secret})
            self.assertEqual(status, 303)
            cookie = headers["Set-Cookie"].split(";")[0]
            status, page, headers = self.request(port, "GET", TICKET, cookie=cookie)
            self.assertEqual(status, 200)
            token = re.search(r'name="token" value="([^"]+)"', page).group(1)
            browser = headers["Set-Cookie"].split(";")[0]
            status, _, _ = self.request(port, "POST", TICKET + "/answer", cookie=f"{cookie}; {browser}",
                                        data={"token": token, "text": "Keep."})
            self.assertEqual(status, 200)
            self.assertEqual(self.runs.read_text(encoding="utf-8").splitlines(), ["posted"])
            status, _, _ = self.request(port, "GET", f"/key?secret={self.secret}")
            self.assertEqual(status, 200)
            server.terminate()
            out, err = server.communicate(timeout=LIMIT)
            self.assertNotIn(self.secret, out + err)
            self.assertNotIn(replacement, out + err)
        with self.serving(env) as (port, _):
            self.assertEqual(self.request(port, "POST", "/key", data={"secret": self.secret})[0], 403)
            self.assertEqual(self.request(port, "POST", "/key", data={"secret": replacement})[0], 303)

    def test_page_with_a_secret_links_to_the_key_form(self):
        self.file.write_text(self.secret, encoding="ascii")
        env = self.env | {"FELL_SECRET_FILE": str(self.file)}
        result = self.cli(["page", "ticket", "5012"], env)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn('href="/key"', result.stdout)
        self.assertNotIn('action="/ticket/5012/answer"', result.stdout)
        self.assertNotIn(self.secret, result.stdout)

    def test_key_admission_uses_host_as_sent(self):
        self.file.write_text(self.secret, encoding="ascii")
        env = self.env | {"FELL_SECRET_FILE": str(self.file)}
        with self.serving(env) as (port, _):
            local = f"127.0.0.1:{port}"
            for target, host in ((f"http://{local}/key", "other.example"),
                                 ("http://other.example/key", local)):
                with self.subTest(target=target, host=host):
                    status, body, headers = self.request(port, "POST", target, host=host, data={"secret": self.secret})
                    self.assertEqual((status, body, headers.get("Set-Cookie")), (403, "", None))

    def test_sample_starts_with_a_folder_as_the_setting_pin(self):
        env = self.env | {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample"),
                          "FELL_SECRET_FILE": str(self.folder)}
        with self.serving(env) as (port, _):
            self.assertEqual(self.request(port, "GET", "/now")[0], 200)
