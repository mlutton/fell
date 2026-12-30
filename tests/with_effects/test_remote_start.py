"""Remote access settings at start: a bad one and the old device setting stop Fell before it listens,
run as a real process; a good host reaches the app that `serve` runs; and the running server reads
repeated and empty forwarding headers as refusals."""

import os
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from fell.core import environment
from fell.shell.app import main

ROOT = Path(__file__).resolve().parents[2]
HOST, DEVICES = "FELL_REMOTE_HOST", "FELL_REMOTE_DEVICES"
NAME = "fell.example:8430"
SECONDS = 10


def free_port():
    """A free port that is not one a person's own Fell uses."""
    while True:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        if port not in (8420, 8430):
            return port


def environment_for(port, settings):
    env = environment.git_environment(os.environ, os.devnull)
    for name in (HOST, DEVICES):
        env.pop(name, None)
    env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(ROOT / "sample"), FELL_PORT=str(port),
               PYTHONDONTWRITEBYTECODE="1", **settings)
    return env


class RemoteSettingsAtStart(unittest.TestCase):
    def assert_stops_with_one_line(self, args, settings):
        try:
            done = subprocess.run([sys.executable, "-m", "fell.shell.app", *args], cwd=ROOT,
                                  env=environment_for(free_port(), settings), capture_output=True, text=True,
                                  timeout=SECONDS, check=False)
        except subprocess.TimeoutExpired:
            self.fail(f"{args} with {settings} was still running after {SECONDS} seconds")
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1)
        self.assertIn("did not run", done.stderr)
        return done.stderr

    def test_the_old_device_setting_stops_serve_and_page(self):
        for args, settings in (
            (["serve"], {DEVICES: "192.0.2.7", HOST: NAME}),
            (["serve"], {DEVICES: "192.0.2.7"}),
            (["page", "now"], {DEVICES: "192.0.2.7", HOST: NAME}),
        ):
            with self.subTest(args=args, settings=settings):
                self.assertIn(DEVICES, self.assert_stops_with_one_line(args, settings))

    def test_a_bad_host_stops_serve(self):
        """The exit is unchanged; the line now says Fell did not run."""
        self.assertIn(HOST, self.assert_stops_with_one_line(["serve"], {HOST: "127.0.0.1"}))

    def test_a_good_host_reaches_the_app_that_serve_runs_on_the_loopback_address(self):
        """The forward's 200 is the changed behaviour; the loopback address is unchanged."""
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample"), HOST: "Fell.Example:8430"}
        served = []
        code = main(["serve"], env, mock.Mock(), mock.Mock(),
                    run=lambda app, host, port: served.append((app, host)))
        self.assertEqual(code, 0)
        app, host = served[0]
        self.assertEqual(host, "127.0.0.1")
        response = app.test_client().get("/now", headers={"Host": NAME, "X-Forwarded-For": "192.0.2.9"})
        self.assertEqual(response.status_code, 200)


class OverTheRealServer(unittest.TestCase):
    """What a test client cannot send, to `serve` run as a process, which serves through `run_server`."""

    def setUp(self):
        self.port = free_port()
        self.process = subprocess.Popen(
            [sys.executable, "-m", "fell.shell.app", "serve"], cwd=ROOT,
            env=environment_for(self.port, {HOST: NAME}), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(self.stop)
        end = time.monotonic() + SECONDS
        while True:
            self.assertIsNone(self.process.poll(), "serve ended instead of listening")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                return
            except OSError:
                self.assertLess(time.monotonic(), end, "serve did not listen in time")
                time.sleep(0.05)

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(SECONDS)

    def status(self, *lines):
        request = "\r\n".join(("GET /now HTTP/1.1", *lines, "Connection: close", "", ""))
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=SECONDS) as connection:
                connection.sendall(request.encode("ascii"))
                data = b""
                while b"\r\n" not in data:
                    chunk = connection.recv(4096)
                    if not chunk:
                        break
                    data += chunk
        except TimeoutError:
            self.fail(f"no answer within {SECONDS} seconds to {lines}")
        return data.split(b"\r\n", 1)[0].decode("ascii").split(" ")[1]

    def test_a_forward_is_answered_and_a_repeated_or_empty_header_is_refused(self):
        host, sender = f"Host: {NAME}", "X-Forwarded-For: 192.0.2.9"
        self.assertEqual(self.status(host, sender), "200")
        for label, lines in (
            ("a second For line", (host, sender, "X-Forwarded-For: 192.0.2.10")),
            ("a second Host line", (host, host, sender)),
            ("an empty Proto", (host, sender, "X-Forwarded-Proto:")),
        ):
            with self.subTest(label):
                self.assertEqual(self.status(*lines), "403")


if __name__ == "__main__":
    unittest.main()
