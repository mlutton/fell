"""Home cost wiring using a stand-in checkout and a virtual poll interval."""

import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fell.core import environment
from fell.shell import app, sample

ROOT = Path(__file__).resolve().parents[2]
COST_ARGV = ("--json", "--view", "cost", "--cost-cache")
WORK_ARGV = ("--json", "--view", "both")
CLI_LIMIT_SECONDS = 10


class HomeCostRead(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.checkout = Path(scratch.name)
        scripts = self.checkout / "scripts"
        scripts.mkdir()
        for name, body in {
            "work-status": 'feed = "work-status-cost" if "cost" in sys.argv[1:] else "work-status-both"\n',
            "plan-view": 'feed = "plan-view"\n',
            "ticket-view": 'feed = "ticket-" + sys.argv[1]\n',
        }.items():
            script = scripts / name
            script.write_text(
                f"#!{sys.executable}\nimport json\nimport sys\nfrom pathlib import Path\n{body}"
                'checkout = Path(sys.argv[0]).resolve().parent.parent\n'
                'with (checkout / "commands").open("a") as log:\n'
                '    print(json.dumps([Path(sys.argv[0]).name, *sys.argv[1:]]), file=log)\n'
                'print((checkout / (feed + ".json")).read_text())\n',
                encoding="utf-8",
            )
            script.chmod(0o700)
        for name in ("work-status-both", "plan-view", "ticket-5011"):
            (self.checkout / (name + ".json")).write_bytes((ROOT / "sample" / (name + ".json")).read_bytes())
        # Written here, not copied from the sample, so that a tree without the cost view fails by assertion.
        cost = {
            "version": 1, "repo": "sample-org/sample-home", "read_at": "2031-03-05T11:30:00Z", "days": 7,
            "not_read": [], "reads": {"files": 1, "opened": 1, "cache": "rebuilt"},
            "cost": [{"ticket": 5011, "title": "A seed ticket", "closed": False, "total_weighted": 1560,
                      "parts": [], "not_counted": [], "codex": []}],
        }
        (self.checkout / "work-status-cost.json").write_text(json.dumps(cost), encoding="utf-8")
        self.env = environment.git_environment(os.environ, os.devnull)
        self.env.update(FELL_SOURCE="home", FELL_HOME_CHECKOUT=str(self.checkout),
                        FELL_STATE_DIR=str(self.checkout), FELL_PORT="8420")

    def test_cli_routes(self):
        log = self.checkout / "commands"
        regular = [["work-status", *WORK_ARGV], ["plan-view", "--json"]]
        for args, cost in ((["ticket", "5011"], True), (["work"], True), (["now"], False), (["answers"], False)):
            with self.subTest(args=args):
                log.write_text("", encoding="utf-8")
                result = subprocess.run(
                    [sys.executable, "-B", "-m", "fell.shell.app", "page", *args],
                    env=self.env, cwd=ROOT,
                    capture_output=True, text=True, timeout=CLI_LIMIT_SECONDS, check=False,
                )
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
                expected = regular + ([["work-status", *COST_ARGV]] if cost else [])
                if args[0] == "ticket":
                    expected.append(["ticket-view", "5011"])
                self.assertEqual(calls, expected)
                if cost:
                    self.assertIn("1560", result.stdout)

    def test_command_timeouts(self):
        run_home = app.run_home_in(self.checkout)
        with patch.object(sample.subprocess, "run") as run:
            run.return_value.returncode, run.return_value.stdout = 0, "{}"
            for words, limit_seconds in (
                (("work-status", *WORK_ARGV), 120), (("plan-view", "--json"), 120),
                (("work-status", *COST_ARGV), 600),
            ):
                with self.subTest(words=words):
                    self.assertEqual(run_home(words), (0, "{}"))
                    self.assertEqual(run.call_args.kwargs["timeout"], limit_seconds)

    def test_recheck_still_reads_only_the_regular_feeds(self):
        commands = []
        secret = secrets.token_urlsafe(24)
        secret_file = self.checkout / "post-secret"
        secret_file.write_text(secret, encoding="ascii")
        self.env["FELL_SECRET_FILE"] = str(secret_file)

        def read(argv, **kwargs):
            commands.append(tuple(argv[1:]))
            return 1, None

        def serve(flask_app, host, port):
            client = flask_app.test_client()
            client.set_cookie("fell_key", secret)
            response = client.post(
                "/now/recheck", data="", content_type="application/x-www-form-urlencoded",
                headers={"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}"},
            )
            self.assertEqual(response.status_code, 200)

        with patch.object(app, "start_poller"), patch.object(app, "start_cost_poller", create=True), \
                patch.object(app, "run_command", side_effect=read), \
                patch.object(app, "checkout_state", return_value=(None, None)):
            self.assertEqual(app.main(["serve"], self.env, io.StringIO(), io.StringIO(), run=serve), 0)
        self.assertEqual(commands, [WORK_ARGV, ("--json",)])

    def test_cost_poller_fires_then_waits_between_reads(self):
        events = []

        class Stop:
            def wait(self, seconds):
                events.append(seconds)
                return len(events) == 4

        self.assertTrue(hasattr(app, "start_cost_poller"))
        thread = app.start_cost_poller(lambda: events.append("read"), Stop())
        join_seconds = 5
        thread.join(timeout=join_seconds)
        self.assertEqual(events, ["read", 1800, "read", 1800])
