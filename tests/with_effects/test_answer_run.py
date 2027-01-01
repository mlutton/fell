"""Run the answer wrapper against a stand-in created in a temporary checkout."""

import ctypes
import json
import os
import secrets
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fell.core import environment
from fell.shell import app
from fell.shell.sample import AnswerStarted, run_answer_in

TEXT = "a \"quoted\" $(touch PWNED) ; `id` 'x' é\n"
RECORD = """
import json
import os
import stat
import sys
from pathlib import Path

path = Path(sys.argv[2])
print(json.dumps(dict(
    argv=sys.argv[1:], text_bytes=list(path.read_bytes()),
    file_mode=stat.S_IMODE(path.stat().st_mode), folder_mode=stat.S_IMODE(path.parent.stat().st_mode),
    stdin=sys.stdin.read(), cwd=os.getcwd(), environment=os.environ["FELL_TEST_ANSWER"],
    session=os.getsid(0) == os.getpid(),
)), flush=True)
"""
WAIT = """
import subprocess
import time

subprocess.Popen([sys.executable, "-B", "-c",
    "import os, time; from pathlib import Path; "
    "Path('grandchild.pid').write_text(str(os.getpid())); time.sleep(6)"],
    env={"PATH": os.environ["PATH"]})
time.sleep(6)
"""


class AnswerRun(unittest.TestCase):
    def setUp(self):
        self.checkout = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.checkout / "scripts").mkdir()
        self.env = environment.git_environment(os.environ, os.devnull)
        self.env["FELL_TEST_ANSWER"] = "from the caller"

    def run_stand_in(self, checkout, limit_seconds):
        with patch.dict(os.environ, self.env, clear=True):
            return run_answer_in(checkout, limit_seconds)(5012, TEXT)

    def script(self, code):
        path = self.checkout / "scripts" / "answer"
        path.write_text(f"#!{sys.executable} -B\n" + RECORD + code, encoding="utf-8")
        path.chmod(0o700)

    def assert_record(self, out):
        record = json.loads(out)
        number, name, *rest = record["argv"]
        self.assertEqual([number, *rest], ["5012", "--via", "fell"])
        self.assertTrue(all(TEXT not in argument for argument in record["argv"]))
        self.assertEqual(bytes(record["text_bytes"]), TEXT.encode("utf-8"))
        self.assertEqual((record["file_mode"], record["folder_mode"]), (0o600, 0o700))
        self.assertEqual(record["stdin"], "")
        self.assertEqual(record["cwd"], str(self.checkout))
        self.assertEqual(record["environment"], "from the caller")
        self.assertTrue(record["session"])
        self.assertFalse((self.checkout / "PWNED").exists())
        self.assertFalse(Path(name).exists())
        self.assertFalse(Path(name).parent.exists())

    def test_literal_file_closed_stdin_and_cleanup_for_each_exit(self):
        for code in (0, 1, 4):
            with self.subTest(code=code):
                self.script(f"print('script detail', file=sys.stderr)\nsys.exit({code})\n")
                end, exit_code, out, err = self.run_stand_in(self.checkout, 5)
                self.assertEqual((end, exit_code, err), ("exited", code, "script detail\n"))
                self.assert_record(out)

    def test_a_file_left_beside_the_answer_keeps_the_result_and_is_removed(self):
        self.script("(path.parent / 'left-behind').write_text('x')\n")
        end, exit_code, out, _ = self.run_stand_in(self.checkout, 5)
        self.assertEqual((end, exit_code), ("exited", 0))
        self.assert_record(out)

    def test_an_unexpected_error_after_the_start_is_raised_as_started(self):
        self.script("")
        with patch("fell.shell.sample._answer_output", side_effect=RuntimeError):
            with self.assertRaises(AnswerStarted):
                self.run_stand_in(self.checkout, 5)

    def test_missing_checkout_or_script_does_not_start(self):
        for checkout in (None, self.checkout):
            with self.subTest(checkout_set=checkout is not None):
                end, code, out, _ = self.run_stand_in(checkout, 5)
                self.assertEqual((end, code, out), ("not_started", None, ""))

    def test_unexpected_temp_folder_failure_raises_before_start(self):
        with patch("fell.shell.sample.tempfile.mkdtemp", side_effect=OSError("could not make folder")):
            with self.assertRaises(OSError):
                self.run_stand_in(self.checkout, 5)

    @unittest.skipUnless(sys.platform == "linux", "the test reaps orphaned grandchildren on Linux")
    def test_timeout_kills_the_group_and_does_not_wait_for_grandchild_pipes(self):
        # Reap the killed orphan here even when the test runs under a PID 1 that never reaps it.
        prctl = ctypes.CDLL(None, use_errno=True).prctl
        previous = ctypes.c_int()
        self.assertEqual(prctl(37, ctypes.byref(previous), 0, 0, 0), 0)
        self.assertEqual(prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(prctl, 36, previous.value, 0, 0, 0)
        self.script(WAIT)
        pid_file = self.checkout / "grandchild.pid"
        try:
            started = time.monotonic()
            end, code, out, _ = self.run_stand_in(self.checkout, 1)
            elapsed_seconds = time.monotonic() - started
            self.assertEqual((end, code), ("timeout", None))
            self.assert_record(out)
            pid = int(pid_file.read_text(encoding="ascii"))
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                if os.waitpid(pid, os.WNOHANG) != (0, 0):
                    break
                time.sleep(0.01)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            self.assertLess(elapsed_seconds, 3)
        finally:
            if pid_file.exists():
                pid = int(pid_file.read_text(encoding="ascii"))
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                else:
                    os.waitpid(pid, 0)


class AnswerSpend(unittest.TestCase):
    def test_second_request_at_unlock_sees_the_token_already_spent(self):
        class AtUnlock:
            after_release = None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                callback, self.after_release = self.after_release, None
                if callback is not None:
                    callback()

        calls = []

        def run_answer(number, text):
            calls.append((number, text))
            return "exited", 0, "https://github.com/sample-org/sample-home/issues/5012#comment", ""

        secret = secrets.token_urlsafe(24)
        lock = AtUnlock()
        kept = app.Kept()
        with patch.object(app, "threading", SimpleNamespace(Lock=iter([AtUnlock(), lock]).__next__)):
            flask_app = app.create_app(8420, kept, lambda: 0, source="home", run_answer=run_answer, secret=secret)
        first, second = flask_app.test_client(), flask_app.test_client()
        for client in (first, second):
            client.set_cookie("fell_key", secret)
        host = {"Host": "localhost:8420"}
        page = first.get("/ticket/5012", headers=host).get_data(as_text=True)
        token = page.split('name="token" value="', 1)[1].split('"', 1)[0]
        second.set_cookie("fell_browser", first.get_cookie("fell_browser").value)
        data = {"token": token, "text": "Answer text"}
        statuses = []

        def submit_again():
            statuses.append(second.post("/ticket/5012/answer", headers=host, data=data).status_code)
            self.assertEqual(calls, [])

        lock.after_release = submit_again
        response = first.post("/ticket/5012/answer", headers=host, data=data)
        self.assertEqual((response.status_code, statuses), (200, [403]))
        self.assertEqual(calls, [(5012, "Answer text")])
