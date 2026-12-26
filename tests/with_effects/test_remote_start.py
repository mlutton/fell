"""Remote access settings at start: bad ones stop Fell before it listens, run as a real process, and a
good pair reaches the app that `serve` runs."""

import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from fell.core import environment
from fell.shell.app import main

ROOT = Path(__file__).resolve().parents[2]
HOST, DEVICES = "FELL_REMOTE_HOST", "FELL_REMOTE_DEVICES"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def run(args, settings):
    env = environment.git_environment(os.environ, os.devnull)
    for name in (HOST, DEVICES):
        env.pop(name, None)
    env.update(FELL_SOURCE="sample", FELL_SAMPLE_DIR=str(ROOT / "sample"), FELL_PORT=str(free_port()),
               PYTHONDONTWRITEBYTECODE="1", **settings)
    return subprocess.run([sys.executable, "-m", "fell.shell.app", *args], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=20, check=False)


class RemoteSettingsAtStart(unittest.TestCase):
    def assert_one_line(self, done):
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1)

    def test_one_setting_without_the_other_names_both(self):
        for settings in ({HOST: "fell.example"}, {DEVICES: "192.0.2.7"}):
            with self.subTest(settings=settings):
                done = run(["serve"], settings)
                self.assert_one_line(done)
                self.assertIn(HOST, done.stderr)
                self.assertIn(DEVICES, done.stderr)

    def test_page_and_a_bad_value_are_refused_too(self):
        for args, settings in (
            (["page", "now"], {DEVICES: "192.0.2.7"}),
            (["serve"], {HOST: "127.0.0.1", DEVICES: "192.0.2.7"}),
        ):
            with self.subTest(args=args, settings=settings):
                self.assert_one_line(run(args, settings))

    def test_a_good_pair_reaches_the_app_that_serve_runs(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(ROOT / "sample"), HOST: "Fell.Example",
               DEVICES: "192.0.2.7"}
        served = []
        code = main(["serve"], env, mock.Mock(), mock.Mock(), run=lambda app, host, port: served.append(app))
        self.assertEqual(code, 0)
        response = served[0].test_client().get("/now", headers={
            "Host": "fell.example", "X-Forwarded-For": "192.0.2.7", "X-Forwarded-Proto": "https",
        })
        self.assertEqual(response.status_code, 200)


if __name__ == "__main__":
    unittest.main()
