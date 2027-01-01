"""Read tickets through stand-in commands in a temporary checkout."""

import contextlib
import ctypes
import io
import json
import os
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fell.core import environment
from fell.shell import app, sample

ROOT = Path(__file__).resolve().parents[2]
HOST = {"Host": "localhost:8420"}
TITLE = "Check the café seed list"
SCOPE = "Count each seed variety."
RECORD = """
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

with Path("runs.jsonl").open("a", encoding="utf-8") as log:
    print(json.dumps([sys.argv[1:], os.getcwd(), os.environ["FELL_TEST_TICKET"]]), file=log)
print("stand-in diagnostic", file=sys.stderr)
"""
VALUE = {
    "version": 1, "repo": "sample-org/sample-home", "not_read": [], "number": 5012,
    "ticket": {
        "title": TITLE, "state": "open", "labels": [],
        "url": "https://github.com/sample-org/sample-home/issues/5012",
        "blocked_by": [], "blocks": [], "pulls": [],
    },
    "scope": {
        "heading": "Body", "url": "https://github.com/sample-org/sample-home/issues/5012",
        "created": "2031-03-04T12:00:00Z", "author": "sample-owner", "body": SCOPE,
    },
    "newest": None, "question": None,
}


class TicketRead(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        scripts = self.checkout / "scripts"
        scripts.mkdir()
        self.path = scripts / "ticket-view"
        self.log = self.checkout / "runs.jsonl"
        self.env = environment.git_environment(os.environ, os.devnull)
        self.env.update(FELL_SOURCE="home", FELL_HOME_CHECKOUT=str(self.checkout), FELL_TEST_TICKET="caller marker",
                        PATH=str(scripts))
        for command in ("git", "work-status", "plan-view"):
            self.write_script(scripts / command, "raise SystemExit(1)\n")

    def write_script(self, path, code):
        path.write_text(f"#!{sys.executable} -B\n" + code, encoding="utf-8")
        path.chmod(0o700)

    def script(self, code):
        self.write_script(self.path, RECORD + code)

    def print_ticket(self, exit_code=0, **changes):
        value = VALUE | changes
        self.script(f"""
value = {value!r}
value["read_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sys.stdout.buffer.write(json.dumps(value, ensure_ascii=False).encode("utf-8"))
sys.exit({exit_code})
""")

    def cli_page(self):
        done = subprocess.run(
            [sys.executable, "-B", "-m", "fell.shell.app", "page", "ticket", "5012"],
            cwd=ROOT, env=self.env, capture_output=True, encoding="utf-8", timeout=10, check=False,
        )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn("stand-in diagnostic", done.stdout)
        return done.stdout

    def assert_runs(self, count=1):
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        self.assertEqual([json.loads(line) for line in lines], [[["5012"], str(self.checkout), "caller marker"]] * count)

    def test_cli_reads_ticket_once_with_caller_environment(self):
        self.print_ticket()
        page = self.cli_page()
        self.assertIn(TITLE, page)
        self.assertIn(SCOPE, page)
        self.assert_runs()

    def test_relative_checkout_runs_the_same_command(self):
        self.print_ticket()
        with patch.dict(os.environ, self.env, clear=True), contextlib.chdir(self.checkout.parent):
            code, value = sample.run_ticket_in(self.checkout.name, 10)(5012)
        self.assertEqual(code, 0)
        self.assertEqual(value["ticket"]["title"], TITLE)
        self.assert_runs()

    def test_serve_reads_once_on_get(self):
        self.print_ticket()

        def exercise(flask_app, host, port):
            response = flask_app.test_client().get("/ticket/5012", headers=HOST)
            self.assertEqual(response.status_code, 200)
            self.assertIn(TITLE, response.get_data(as_text=True))
            self.assertIn(SCOPE, response.get_data(as_text=True))

        err = io.StringIO()
        secret_file = self.checkout / "post-secret"
        secret_file.write_text(secrets.token_urlsafe(24), encoding="ascii")
        self.env["FELL_SECRET_FILE"] = str(secret_file)
        with patch.dict(os.environ, self.env, clear=True), patch.object(app, "start_poller"):
            self.assertEqual(app.main(["serve"], self.env, io.StringIO(), err, run=exercise), 0)
        self.assertEqual(err.getvalue(), "")
        self.assert_runs()

    def test_partial_ticket_names_the_unread_part(self):
        self.print_ticket(3, not_read=["comments"])
        page = self.cli_page()
        self.assertIn(TITLE, page)
        self.assertIn("In part: comments was not read.", page)
        self.assert_runs()

    def test_ticket_with_no_scope(self):
        self.print_ticket(scope=None)
        page = self.cli_page()
        self.assertIn(TITLE, page)
        self.assertIn("No scope is written yet.", page)
        self.assert_runs()

    def test_failed_reads_show_the_reason(self):
        cases = (
            ("missing script", None, "exit 1"),
            ("exit", "sys.exit(1)", "exit 1"),
            ("text", "print('not JSON')", "not JSON"),
            ("nothing printed", "sys.exit(0)", "not JSON"),
            ("duplicate key", """print('{"number": 5012, "number": 5011}')""", "not JSON"),
            ("NaN", """print('{"number": NaN}')""", "not JSON"),
            ("invalid UTF-8", r"sys.stdout.buffer.write(b'\xff')", "exit 1"),
        )
        for count, (name, code, reason) in enumerate(cases):
            with self.subTest(name=name):
                if code is not None:
                    self.script(code)
                page = self.cli_page()
                self.assertIn('class="read failed"', page)
                self.assertIn(f"failed ({reason})", page)
                self.assertNotIn("Traceback", page)
                self.assert_runs(count)

    @unittest.skipUnless(sys.platform == "linux", "the test reaps the orphaned child on Linux")
    def test_timeout_kills_the_group_with_inherited_output_pipes(self):
        # Reap the orphan even when PID 1 does not.
        prctl = ctypes.CDLL(None, use_errno=True).prctl
        previous = ctypes.c_int()
        self.assertEqual(prctl(37, ctypes.byref(previous), 0, 0, 0), 0)
        self.assertEqual(prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(prctl, 36, previous.value, 0, 0, 0)
        self.script("""
import subprocess
import time

child = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(6)"], env=os.environ)
Path("child.pid").write_text(str(child.pid), encoding="ascii")
time.sleep(6)
""")
        pid_file = self.checkout / "child.pid"
        try:
            with patch.dict(os.environ, self.env, clear=True):
                reader = sample.run_ticket_in(self.checkout, 1)
                started = time.monotonic()
                result = reader(5012)
                elapsed_seconds = time.monotonic() - started
            self.assertEqual(result, (1, None))
            self.assertLess(elapsed_seconds, 5)
            pid = int(pid_file.read_text(encoding="ascii"))
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                if os.waitpid(pid, os.WNOHANG) != (0, 0):
                    break
                time.sleep(0.01)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            if pid_file.exists():
                pid = int(pid_file.read_text(encoding="ascii"))
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                else:
                    os.waitpid(pid, 0)
