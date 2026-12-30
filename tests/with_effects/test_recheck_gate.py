"""Tests of the one read gate the poller and Recheck now share, with threads, a stand-in read held on an
event and a clock the test moves; and of the button over the real server, started as a process."""

import html
import http.client
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from fell.core import environment
from fell.core.screens import time_text
from fell.shell import app as shell_app
from fell.shell.app import ReadGate, main

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"
WAIT = 10
# Longer than the test waits for a caller to ask, so a caller stuck on the lock fails the test.
HELD = 3 * WAIT


class Clock:
    """A clock the test moves. `asked` counts its calls, so a test can wait until a caller has asked."""

    def __init__(self):
        self.now = 0
        self.asked = threading.Semaphore(0)

    def __call__(self):
        value = self.now
        self.asked.release()
        return value


class HeldRead:
    """A stand-in read that waits for `go`, counts its calls and how many ran at once, and raises the
    first `failures` times."""

    def __init__(self, failures=0):
        self.go = threading.Event()
        self.entered = threading.Event()
        self.calls = self.running = self.most = 0
        self.failures = failures
        self._lock = threading.Lock()

    def __call__(self):
        with self._lock:
            self.calls += 1
            number = self.calls
            self.running += 1
            self.most = max(self.most, self.running)
        self.entered.set()
        self.go.wait(HELD)
        with self._lock:
            self.running -= 1
        if number <= self.failures:
            raise RuntimeError("the read broke")
        return True


class RecheckGate(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.threads = []
        self.results = []

    def start(self, gate, by_press):
        def call():
            try:
                self.results.append(gate.read(by_press=by_press))
            except RuntimeError:
                self.results.append("raised")

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        self.threads.append(thread)

    def wait_for_calls(self, count):
        for _ in range(count):
            self.assertTrue(self.clock.asked.acquire(timeout=WAIT))

    def join(self):
        for thread in self.threads:
            thread.join(WAIT)
            self.assertFalse(thread.is_alive())

    def held(self, by_press, later_presses_at):
        """A read by `by_press` held open at 0, a press at each later time, then the clock at 40 and the
        read released."""
        read = HeldRead()
        gate = ReadGate(read, self.clock)
        self.start(gate, by_press)
        self.assertTrue(read.entered.wait(WAIT))
        self.wait_for_calls(2)
        for at in later_presses_at:
            self.clock.now = at
            self.start(gate, True)
            self.wait_for_calls(1)
        self.clock.now = 40
        read.go.set()
        self.join()
        self.assertEqual(read.most, 1)
        self.assertEqual(self.results, [True] * len(self.threads))
        return read

    def test_two_presses_three_seconds_apart_make_one_read(self):
        self.assertEqual(self.held(True, [3]).calls, 1)

    def test_any_number_of_presses_during_a_read_make_one_more(self):
        self.assertEqual(self.held(True, [20, 25, 30]).calls, 2)

    def test_a_press_after_a_polls_read_started_reads_again(self):
        self.assertEqual(self.held(False, [3]).calls, 2)

    def test_a_read_that_raises_frees_the_lock_and_counts_until_ten_seconds_pass(self):
        read = HeldRead(failures=1)
        read.go.set()
        gate = ReadGate(read, self.clock)
        self.start(gate, True)
        self.join()
        self.clock.now = 10
        self.start(gate, True)
        self.join()
        self.clock.now = 11
        self.start(gate, True)
        self.join()
        self.assertEqual((self.results, read.calls), (["raised", False, True], 2))

    def test_a_read_that_raises_after_a_good_one_is_not_reused_as_good(self):
        ends = iter([True, RuntimeError("the read broke")])

        def read():
            end = next(ends)
            if isinstance(end, Exception):
                raise end
            return end

        gate = ReadGate(read, self.clock)
        for at in (0, 11, 14):
            self.clock.now = at
            self.start(gate, True)
            self.join()
        self.assertEqual(self.results, [True, "raised", False])

    def test_a_home_poll_that_waited_is_stamped_with_the_time_after_the_wait(self):
        clock, stamps, seconds = Clock(), [], [1000000]
        entered, go = threading.Event(), threading.Event()

        def read_all(env, run_home, now):
            stamps.append(now)
            entered.set()
            go.wait(WAIT)
            return []

        class HookedGate(ReadGate):
            def __init__(self, read, monotonic):
                def hooked():
                    clock.asked.release()
                    return monotonic()

                super().__init__(read, hooked)

        def run(app, host, port):
            poll = polls[0]
            first = threading.Thread(target=poll, daemon=True)
            first.start()
            self.assertTrue(entered.wait(WAIT))
            for _ in range(2):
                self.assertTrue(clock.asked.acquire(timeout=WAIT))
            second = threading.Thread(target=poll, daemon=True)
            second.start()
            self.assertTrue(clock.asked.acquire(timeout=WAIT))
            seconds[0] = 2000000
            go.set()
            first.join(WAIT)
            second.join(WAIT)

        polls = []
        env = {"FELL_SOURCE": "home", "FELL_HOME_CHECKOUT": "/a/checkout"}
        with mock.patch.object(shell_app, "start_poller", side_effect=lambda poll, stop: polls.append(poll)), \
                mock.patch.object(shell_app, "ReadGate", HookedGate), \
                mock.patch.object(shell_app, "read_all", read_all), \
                mock.patch.object(shell_app, "whole_seconds", lambda: seconds[0]), \
                mock.patch.object(shell_app, "checkout_state", return_value=(None, None)):
            self.assertEqual(main(["serve"], env, io.StringIO(), io.StringIO(), run=run), 0)
        self.assertEqual(stamps, [time_text(1000000), time_text(2000000)])


class RecheckOverTheRealServer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "sample"
        shutil.copytree(SAMPLE, self.folder)
        self.change(lambda value: value.update(not_read=[]))
        self.port = 8430
        while self.port == 8430:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                self.port = probe.getsockname()[1]
        env = environment.git_environment(os.environ, os.devnull)
        env = {name: value for name, value in env.items() if not name.startswith("FELL_")}
        env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(self.folder), FELL_PORT=str(self.port))
        self.server = subprocess.Popen(
            [sys.executable, "-B", "-m", "fell.shell.app", "serve"], cwd=ROOT, env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop)
        self.wait_until_listening()

    def stop(self):
        self.server.terminate()
        try:
            self.server.wait(WAIT)
        finally:
            self.server.kill()
            self.server.wait()

    def wait_until_listening(self):
        deadline = time.monotonic() + WAIT
        while True:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                return
            except OSError:
                if time.monotonic() > deadline or self.server.poll() is not None:
                    raise
                time.sleep(0.05)

    def change(self, edit):
        path = self.folder / "work-status-both.json"
        value = json.loads(path.read_text(encoding="utf-8"))
        edit(value)
        path.write_text(json.dumps(value), encoding="utf-8")

    def request(self, method, target, headers, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.putrequest(method, target, skip_host=True, skip_accept_encoding=True)
            for name, value in headers.items():
                connection.putheader(name, value)
            if body is not None:
                connection.putheader("Content-Length", str(len(body)))
            connection.endheaders(body)
            response = connection.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            connection.close()

    def now_page(self):
        status, page = self.request("GET", "/now", {"Host": f"127.0.0.1:{self.port}"})
        self.assertEqual(status, 200)
        return page

    def test_a_refused_press_reads_nothing_and_the_pages_own_press_reads(self):
        row = '<span class="num">5017</span>'
        page = self.now_page()
        self.assertIn(row, page)
        body = urlencode([
            (name, html.unescape(value))
            for name, value in re.findall(r'<input type="hidden" name="(seen(?:_title)?)" value="([^"]*)">', page)
        ]).encode("ascii")
        self.change(lambda value: value.update(
            needs=[need for need in value["needs"] if need["number"] != 5017]))
        own = f"127.0.0.1:{self.port}"
        form = {"Content-Type": "application/x-www-form-urlencoded"}

        status, _ = self.request(
            "POST", "/now/recheck", {"Host": own, "Origin": "http://evil.example", **form}, body)
        self.assertEqual(status, 403)
        self.assertIn(row, self.now_page())
        status, _ = self.request(
            "POST", f"http://{own}/now/recheck",
            {"Host": "evil.example", "Origin": "http://evil.example", **form}, body)
        self.assertEqual(status, 403)
        self.assertIn(row, self.now_page())

        status, answer = self.request("POST", "/now/recheck", {"Host": own, "Origin": f"http://{own}", **form}, body)
        self.assertEqual(status, 200)
        self.assertIn("Dropped off: 5017 Choose the label font.", answer)
        self.assertNotIn(row, self.now_page())


if __name__ == "__main__":
    unittest.main()
