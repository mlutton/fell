"""Stop Fell while stand-in commands in a temporary checkout are running."""

import ctypes
import http.client
import io
import json
import os
import secrets
import re
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

from fell.core import environment
from fell.shell import app, sample

ROOT = Path(__file__).resolve().parents[2]
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
LINK = "https://github.com/sample-org/sample-home/issues/5012#issuecomment-1"
WAITING = "fell: waiting for an answer that is still posting"
MAY_HAVE_POSTED = "fell: ended the answer command on ticket 5012; it may have posted"
VALUE = {
    "version": 1, "repo": "sample-org/sample-home", "not_read": [], "number": 5012,
    "ticket": {
        "title": "Check the seed list", "state": "open", "labels": [],
        "url": "https://github.com/sample-org/sample-home/issues/5012",
        "blocked_by": [], "blocks": [], "pulls": [],
    },
    "scope": None, "newest": None, "question": None,
}
# Reads at once while the file `quick` exists; else starts a child in its group and stays.
TICKET_VIEW = """
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

if Path("leader-ends").exists():
    child = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"], env=os.environ)
    Path(f"read-{os.getpid()}.pids").write_text(f"{os.getpid()} {child.pid}")
    sys.exit(0)
if Path("quick").exists():
    value = VALUE
    value["read_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(json.dumps(value))
    sys.exit(0)
child = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"], env=os.environ)
Path(f"read-{os.getpid()}.pids").write_text(f"{os.getpid()} {child.pid}")
time.sleep(30)
"""
# Waits for the file `release`, then ends as the file `outcome` says.
ANSWER = """
import os
import sys
import time
from pathlib import Path

Path(f"answer-{os.getpid()}.tmp").write_text(f"{os.getpid()} {sys.argv[2]}")
os.replace(f"answer-{os.getpid()}.tmp", f"answer-{os.getpid()}.started")
deadline = time.monotonic() + 30
while not Path("release").exists():
    if time.monotonic() > deadline:
        sys.exit(9)
    time.sleep(0.02)
Path(f"answer-{os.getpid()}.done").write_text("done")
if Path("refuse").exists():
    print("no \\x1b[31mscope", file=sys.stderr)
    sys.exit(1)
print(LINK)
"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@unittest.skipUnless(sys.platform == "linux", "the tests reap orphaned stand-ins on Linux")
class StopTest(unittest.TestCase):
    def setUp(self):
        prctl = ctypes.CDLL(None, use_errno=True).prctl
        previous = ctypes.c_int()
        self.assertEqual(prctl(37, ctypes.byref(previous), 0, 0, 0), 0)
        self.assertEqual(prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(prctl, 36, previous.value, 0, 0, 0)
        self.checkout = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        scripts = self.checkout / "scripts"
        scripts.mkdir()
        self.scripts = scripts
        self.write_script("ticket-view", f"VALUE = {VALUE!r}\n" + TICKET_VIEW)
        self.write_script("answer", f"LINK = {LINK!r}\n" + ANSWER)
        for command in ("git", "work-status", "plan-view"):
            self.write_script(command, "raise SystemExit(1)\n")
        self.port = free_port()
        self.secret = secrets.token_urlsafe(24)
        secret_file = self.checkout / "post-secret"
        secret_file.write_text(self.secret, encoding="ascii")
        self.env = environment.git_environment(os.environ, os.devnull)
        self.env.update(FELL_SOURCE="home", FELL_SECRET_FILE=str(secret_file), FELL_HOME_CHECKOUT=str(self.checkout), FELL_PORT=str(self.port),
                        PATH=str(scripts), PYTHONUNBUFFERED="")
        self.fell = None
        self.connections = []
        self.addCleanup(self.clean_up)

    def write_script(self, name, code):
        path = self.scripts / name
        path.write_text(f"#!{sys.executable} -B\n" + code, encoding="utf-8")
        path.chmod(0o700)

    def clean_up(self):
        for connection in self.connections:
            connection.close()
        if self.fell is not None:
            if self.fell.poll() is None:
                self.fell.kill()
            self.fell.wait(timeout=5)
            if self.fell.stderr is not None:
                self.fell.stderr.close()
        for pid in self.stand_ins():
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass

    def stand_ins(self):
        pids = []
        for path in self.checkout.glob("read-*.pids"):
            pids += [int(text) for text in path.read_text().split()]
        for path in self.checkout.glob("answer-*.started"):
            pids.append(int(path.read_text().split()[0]))
        return pids

    # Starting and watching Fell.

    def start(self, arguments=("serve",), *, ignored=(), code=None, stderr=None):
        def set_signals():
            for number in SIGNALS:
                signal.signal(number, signal.SIG_IGN if number in ignored else signal.SIG_DFL)

        program = ["-m", "fell.shell.app"] if code is None else ["-c", code]
        with open(self.checkout / "stderr.txt", "wb") as log:
            self.fell = subprocess.Popen(
                [sys.executable, "-B", *program, *arguments], cwd=ROOT, env=self.env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=log if stderr is None else stderr,
                start_new_session=True, preexec_fn=set_signals,
            )
        if arguments == ("serve",):
            self.wait_for(self.listening, "Fell to listen")

    def listening(self):
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                return True
        except ConnectionRefusedError:
            return False

    def wait_for(self, found, what, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = found()
            if value:
                return value
            time.sleep(0.01)
        self.fail(f"timed out waiting for {what}; standard error: {self.said()}")

    def said(self):
        path = self.checkout / "stderr.txt"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def says(self, text):
        self.wait_for(lambda: text in self.said(), text)

    def ends(self, seconds=5):
        try:
            return self.fell.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            self.fail(f"Fell did not end; standard error: {self.said()}")

    def stays(self, seconds=0.5):
        with self.assertRaises(subprocess.TimeoutExpired, msg=self.said()):
            self.fell.wait(timeout=seconds)

    def send(self, *numbers):
        for number in numbers:
            os.kill(self.fell.pid, number)

    def assert_dead(self, pid):
        def dead():
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            return False

        self.wait_for(dead, f"process {pid} to be gone", 2)

    # Requests.

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.connections.append(connection)
        connection.request(method, path, body, headers or {})
        return connection

    def start_read(self, count=1):
        """Send a Ticket GET and wait until the `count`th read has started."""
        self.request("GET", "/ticket/5012")
        files = self.wait_for(
            lambda: len(found := list(self.checkout.glob("read-*.pids"))) >= count and found, "a ticket read")
        self.wait_for(lambda: all(len(path.read_text().split()) == 2 for path in files), "the read's ids")
        return [int(text) for path in files for text in path.read_text().split()]

    def form(self):
        """The token and cookie of a fresh Ticket page."""
        (self.checkout / "quick").touch()
        response = self.request("GET", "/ticket/5012", headers={"Cookie": f"fell_key={self.secret}"}).getresponse()
        page = response.read().decode("utf-8")
        cookie = response.getheader("Set-Cookie").split(";")[0]
        return re.search(r'name="token" value="([^"]+)"', page).group(1), cookie

    def post(self, form, count=1):
        """Post an answer and wait until the `count`th answer command has started."""
        token, cookie = form
        body = urllib.parse.urlencode({"token": token, "text": "Yes."})
        self.request("POST", "/ticket/5012/answer", body,
                     {"Content-Type": "application/x-www-form-urlencoded", "Cookie": f"{cookie}; fell_key={self.secret}"})
        files = self.wait_for(
            lambda: len(found := list(self.checkout.glob("answer-*.started"))) >= count and found, "an answer")
        return [(int(pid), Path(name)) for pid, name in (path.read_text().split() for path in files)]

    def release(self):
        (self.checkout / "release").touch()

    def done_count(self):
        return len(list(self.checkout.glob("answer-*.done")))


class TicketRead(StopTest):
    def test_page_ticket_stops_with_its_read(self):
        for number in SIGNALS:
            with self.subTest(signal=number.name):
                for path in self.checkout.glob("read-*.pids"):
                    path.unlink()
                self.start(("page", "ticket", "5012"))
                files = self.wait_for(lambda: list(self.checkout.glob("read-*.pids")), "a ticket read")
                self.wait_for(lambda: len(files[0].read_text().split()) == 2, "the read's ids")
                pids = [int(text) for text in files[0].read_text().split()]
                self.send(number)
                self.assertNotEqual(self.ends(), 0)
                for pid in pids:
                    self.assert_dead(pid)

    def test_serve_stops_with_its_read(self):
        for number in SIGNALS:
            with self.subTest(signal=number.name):
                for path in self.checkout.glob("read-*.pids"):
                    path.unlink()
                self.start()
                pids = self.start_read()
                self.send(number)
                self.assertEqual(self.ends(), 0, self.said())
                for pid in pids:
                    self.assert_dead(pid)

    def test_a_read_whose_first_process_ended_is_killed(self):
        """The first process has ended and a child in its group holds the output open."""
        (self.checkout / "leader-ends").touch()
        for arguments, number in ((("page", "ticket", "5012"), signal.SIGTERM), (("serve",), signal.SIGINT)):
            with self.subTest(command=arguments[0]):
                for path in self.checkout.glob("read-*.pids"):
                    path.unlink()
                self.start(arguments)
                if arguments == ("serve",):
                    leader, child = self.start_read()
                else:
                    files = self.wait_for(lambda: list(self.checkout.glob("read-*.pids")), "a ticket read")
                    self.wait_for(lambda: len(files[0].read_text().split()) == 2, "the read's ids")
                    leader, child = [int(text) for text in files[0].read_text().split()]
                stat = Path(f"/proc/{leader}/stat")
                self.wait_for(lambda: stat.read_text().rsplit(")", 1)[1].split()[0] == "Z", "the first process to end")
                self.send(number)
                self.ends()
                self.assert_dead(child)

    def test_serve_kills_two_reads(self):
        self.start()
        self.start_read()
        pids = self.start_read(2)
        self.assertEqual(len(pids), 4)
        self.send(signal.SIGTERM)
        self.assertEqual(self.ends(), 0, self.said())
        for pid in pids:
            self.assert_dead(pid)


class AnswerWaits(StopTest):
    def begin(self, **options):
        self.start(**options)
        (pid, path), = self.post(self.form())
        return pid, path

    def assert_waited(self, path, count=1):
        self.assertEqual(self.ends(), 0, self.said())
        self.assertEqual(self.done_count(), count)
        self.assertFalse(path.parent.exists())

    def test_each_signal_waits_for_the_answer(self):
        for number in SIGNALS:
            with self.subTest(signal=number.name):
                for path in self.checkout.glob("answer-*"):
                    path.unlink()
                (self.checkout / "release").unlink(missing_ok=True)
                _, path = self.begin()
                self.send(number)
                self.says(WAITING)
                self.stays()
                with self.assertRaises(ConnectionRefusedError):
                    socket.create_connection(("127.0.0.1", self.port), timeout=1)
                self.release()
                self.assert_waited(path)
                self.assertIn("at most 300 s; stop again to end it now", self.said())
                self.assertIn(f"fell: the answer on ticket 5012 ended: posted {LINK}\n", self.said())

    def test_two_hangups_are_one_stop(self):
        for gap in (0.0, 0.05):
            with self.subTest(gap=gap):
                for path in self.checkout.glob("answer-*"):
                    path.unlink()
                (self.checkout / "release").unlink(missing_ok=True)
                _, path = self.begin()
                self.send(signal.SIGHUP)
                time.sleep(gap)
                self.send(signal.SIGHUP)
                self.says(WAITING)
                self.stays()
                self.release()
                self.assert_waited(path)
                self.assertIn(f"ended: posted {LINK}", self.said())

    def test_closed_standard_error_does_not_cut_the_wait(self):
        self.start(stderr=subprocess.PIPE)
        self.fell.stderr.close()
        (_, path), = self.post(self.form())
        self.send(signal.SIGINT)
        self.stays()
        self.release()
        self.assert_waited(path)

    def test_two_answers_are_both_waited_for(self):
        self.start()
        first, second = self.form(), self.form()
        self.post(first)
        answers = self.post(second, 2)
        self.send(signal.SIGINT)
        self.says(WAITING)
        self.stays()
        self.release()
        self.assertEqual(self.ends(), 0, self.said())
        self.assertEqual(self.done_count(), 2)
        self.assertEqual(self.said().count(f"ended: posted {LINK}"), 2)
        self.assertEqual(self.said().count(WAITING), 1)
        for _, path in answers:
            self.assertFalse(path.parent.exists())

    def test_read_beside_an_answer_is_killed_at_once(self):
        _, path = self.begin()
        (self.checkout / "quick").unlink()
        pids = self.start_read()
        self.send(signal.SIGINT)
        for pid in pids:
            self.assert_dead(pid)
        self.stays()
        self.release()
        self.assert_waited(path)

    def test_the_answer_limit_still_holds(self):
        code = ("import os, sys\nfrom fell.shell import app\napp.ANSWER_RUN_SECONDS = 2\n"
                "sys.exit(app.main(sys.argv[1:], os.environ, sys.stdout, sys.stderr))")
        self.start(code=code)
        (pid, path), = self.post(self.form())
        self.send(signal.SIGINT)
        self.says("at most 2 s")
        self.assertEqual(self.ends(), 0, self.said())
        self.assert_dead(pid)
        self.assertFalse(path.parent.exists())
        self.assertIn("ended: unknown; check ticket 5012 on GitHub", self.said())

    def test_refusal_is_shown_escaped(self):
        (self.checkout / "refuse").touch()
        _, path = self.begin()
        self.send(signal.SIGINT)
        self.says(WAITING)
        self.release()
        self.assert_waited(path)
        self.assertIn(r"ended: refused: no \x1b[31mscope", self.said())
        self.assertNotIn("\x1b[31mscope", self.said().split("ended: refused:")[1])


class SecondStop(StopTest):
    def check_ended(self, pid, path):
        self.assertEqual(self.ends(), 0, self.said())
        self.assert_dead(pid)
        self.assertEqual(self.done_count(), 0)
        self.assertFalse(path.parent.exists())
        self.assertIn(MAY_HAVE_POSTED, self.said())
        self.assertNotIn("ended: ", self.said())

    def test_second_stop_ends_the_answer(self):
        for first in SIGNALS:
            for second in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(first=first.name, second=second.name):
                    for path in self.checkout.glob("answer-*"):
                        path.unlink()
                    self.start()
                    (pid, path), = self.post(self.form())
                    self.send(first)
                    self.says(WAITING)
                    self.send(second)
                    self.check_ended(pid, path)

    def test_second_stop_with_no_pause(self):
        self.start()
        (pid, path), = self.post(self.form())
        self.send(signal.SIGINT, signal.SIGTERM)
        self.check_ended(pid, path)


class InterruptAfterTheRecord(StopTest):
    def test_the_read_is_killed(self):
        started = []

        class Interrupted(sample.Stops):
            def start(self, entry, launch):
                started.append(super().start(entry, launch))
                raise KeyboardInterrupt

        with patch.dict(os.environ, self.env, clear=True), self.assertRaises(KeyboardInterrupt):
            sample.run_ticket_in(self.checkout, 5, Interrupted())(5012)
        try:
            self.assertEqual(started[0].wait(timeout=2), -signal.SIGKILL)
        except subprocess.TimeoutExpired:
            self.fail("the read's command was not killed")
        finally:
            started[0].kill()
            started[0].wait(timeout=5)
            for stream in (started[0].stdout, started[0].stderr):
                stream.close()


class Pins(StopTest):
    def test_pins_an_ignored_signal_leaves_serve_serving(self):
        for number in SIGNALS:
            with self.subTest(signal=number.name):
                self.start(ignored=(number,))
                self.send(number)
                self.stays()
                self.assertTrue(self.listening())
                self.fell.kill()
                self.fell.wait(timeout=5)

    def test_pins_page_now_ends_at_a_signal(self):
        self.write_script("work-status", "import time\nfrom pathlib import Path\nPath('polling').touch()\ntime.sleep(30)\n")
        for number in SIGNALS:
            with self.subTest(signal=number.name):
                (self.checkout / "polling").unlink(missing_ok=True)
                self.start(("page", "now"))
                self.wait_for((self.checkout / "polling").exists, "the poll")
                self.send(number)
                self.assertNotEqual(self.ends(), 0)

    def test_pins_a_page_that_cannot_be_printed_says_why(self):
        self.env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(ROOT / "sample"))
        with open("/dev/full", "w") as full:
            done = subprocess.run(
                [sys.executable, "-B", "-m", "fell.shell.app", "page", "now"], cwd=ROOT, env=self.env,
                stdout=full, stderr=subprocess.PIPE, encoding="utf-8", timeout=10, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("No space left on device", done.stderr)

    def serve_in_process(self, run):
        with patch.dict(os.environ, self.env, clear=True), patch.object(app, "start_poller"):
            return app.main(["serve"], self.env, io.StringIO(), io.StringIO(), run=run)

    def test_pins_main_puts_the_handlers_back(self):
        before = [signal.getsignal(number) for number in SIGNALS]
        self.assertEqual(self.serve_in_process(lambda *_: None), 0)
        self.assertEqual([signal.getsignal(number) for number in SIGNALS], before)

        def fail(*_):
            raise RuntimeError("stand-in server failure")

        with self.assertRaises(RuntimeError):
            self.serve_in_process(fail)
        self.assertEqual([signal.getsignal(number) for number in SIGNALS], before)

    def test_pins_main_off_the_main_thread_leaves_the_handlers(self):
        before = [signal.getsignal(number) for number in SIGNALS]
        seen, codes = [], []
        thread = threading.Thread(target=lambda: codes.append(self.serve_in_process(
            lambda *_: seen.append([signal.getsignal(number) for number in SIGNALS]))))
        thread.start()
        thread.join(timeout=5)
        self.assertEqual((codes, seen), ([0], [before]))


class AfterAStop(StopTest):
    def test_no_command_starts(self):
        stops = sample.Stops()
        stops.note("SIGINT")
        (self.checkout / "quick").touch()
        self.release()
        with patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(sample.run_ticket_in(self.checkout, 5, stops)(5012), (1, None))
            self.assertEqual(sample.run_answer_in(self.checkout, 5, stops)(5012, "Yes."), ("not_started", None, "", ""))
        self.assertEqual(self.stand_ins(), [])


if __name__ == "__main__":
    unittest.main()
