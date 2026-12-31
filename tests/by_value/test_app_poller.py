"""Tests of the poller and the settings of `fell.shell.app`, by value with stand-ins for the commands.

A poll reads the two Home commands, stamped with the clock, and keeps what `remember` carries; a
failed poll keeps nothing new; the loop only fires; the settings that are wrong stop the command
with one line before any server is made; and a request starts no command."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fell.core.picture import current_picture
from fell.core.screens import time_text
from fell.core.shapes import SAMPLE_KINDS, parse_time
from fell.core.source import HOME_READS
from fell.shell import app as shell_app
from fell.shell.app import Kept, create_app, main, poll_loop, poll_once, port_of, run_home_in

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "sample"
NOW = parse_time("2031-03-05T12:00:00Z")
HOME_ENV = {"FELL_SOURCE": "home"}


def sample_text(name):
    return (SAMPLE / name).read_text(encoding="utf-8")


def good_home(argv):
    """A stand-in `run_home` that prints the sample's file for each Home command."""
    files = {HOME_READS[0][1]: "work-status-both.json", HOME_READS[1][1]: "plan-view.json"}
    return (0, sample_text(files[tuple(argv)]))


def failing_home(argv):
    return (1, None)


def no_checkout():
    return ("abc1234", 0)


class PollOnce(unittest.TestCase):
    def test_a_poll_keeps_what_remember_carries(self):
        kept = Kept()
        poll_once(HOME_ENV, good_home, no_checkout, kept, NOW)
        reads, checkout = kept.snapshot()
        self.assertEqual([read[0] for read in reads], ["work-status-both", "plan-view"])
        self.assertEqual({read[1] for read in reads}, {time_text(NOW)})
        self.assertEqual(checkout, ("abc1234", 0))

    def test_both_feeds_are_fresh_at_the_same_moment(self):
        kept = Kept()
        poll_once(HOME_ENV, good_home, no_checkout, kept, NOW)
        picture = current_picture(kept.snapshot()[0], NOW, SAMPLE_KINDS)
        self.assertEqual(picture["work-status-both"]["state"], "fresh")
        self.assertEqual(picture["plan-view"]["state"], "fresh")

    def test_a_failed_second_poll_keeps_the_first_good_read_and_the_failed_attempt(self):
        kept = Kept()
        poll_once(HOME_ENV, good_home, no_checkout, kept, NOW)
        poll_once(HOME_ENV, failing_home, no_checkout, kept, NOW + 180)
        reads, _ = kept.snapshot()
        picture = current_picture(reads, NOW + 180, SAMPLE_KINDS)
        row = picture["work-status-both"]
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["good"][1], time_text(NOW))
        self.assertEqual(row["attempt"][1], time_text(NOW + 180))
        self.assertLessEqual(len(reads), 6)

    def test_what_is_kept_never_grows_past_six_reads(self):
        kept = Kept()
        for round_ in range(12):
            poll_once(HOME_ENV, failing_home if round_ % 2 else good_home, no_checkout, kept, NOW + 180 * round_)
        self.assertLessEqual(len(kept.snapshot()[0]), 6)

    def test_a_refused_setting_is_a_failed_poll_that_keeps_nothing_and_does_not_raise(self):
        kept = Kept()
        poll_once({}, good_home, no_checkout, kept, NOW)
        self.assertEqual(kept.snapshot(), ([], (None, None)))

    def test_an_unreadable_source_is_a_failed_poll(self):
        kept = Kept()
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": "/nonexistent-folder-for-the-test"}
        poll_once(env, good_home, no_checkout, kept, NOW)
        self.assertEqual(kept.snapshot()[0], [])


class PollLoop(unittest.TestCase):
    def test_the_first_poll_is_at_once_and_it_stops_when_the_wait_says_so(self):
        waits = iter([False, False, True])
        calls = []
        poll_loop(lambda: calls.append("poll"), lambda: next(waits))
        self.assertEqual(calls, ["poll", "poll", "poll"])

    def test_a_poll_that_raises_does_not_hide_behind_the_loop(self):
        with self.assertRaises(RuntimeError):
            poll_loop(mock.Mock(side_effect=RuntimeError("x")), lambda: True)


class RunHome(unittest.TestCase):
    def test_it_runs_the_two_scripts_in_the_checkout_and_nothing_else(self):
        with mock.patch.object(shell_app, "run_command", return_value=(0, "{}")) as run:
            run_home = run_home_in("/a/checkout")
            for _, argv in HOME_READS:
                run_home(argv)
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [["/a/checkout/scripts/work-status", "--json", "--view", "both"], ["/a/checkout/scripts/plan-view", "--json"]],
        )
        for call in run.call_args_list:
            self.assertEqual(call.kwargs, {"cwd": "/a/checkout"})

    def test_any_other_command_is_refused_without_starting_anything(self):
        with mock.patch.object(shell_app, "run_command", side_effect=AssertionError("started")) as run:
            run_home = run_home_in("/a/checkout")
            for argv in (("work-status",), ("rm", "-r"), ("work-status", "--json", "--view", "both", "--extra"), ()):
                self.assertEqual(run_home(argv), (1, None))
        self.assertEqual(run.call_count, 0)

    def test_the_command_list_is_the_one_in_the_core(self):
        self.assertEqual([argv for _, argv in HOME_READS], [("work-status", "--json", "--view", "both"), ("plan-view", "--json")])


class Settings(unittest.TestCase):
    def run_main(self, argv, env, run=None):
        out, err = io.StringIO(), io.StringIO()
        served = []
        code = main(argv, env, out, err, run=run or (lambda *args: served.append(args)))
        return code, err.getvalue(), served

    def test_a_home_source_without_a_checkout_exits_1_with_one_line_and_starts_no_server(self):
        code, err, served = self.run_main(["serve"], {"FELL_SOURCE": "home"})
        self.assertEqual(code, 1)
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("FELL_HOME_CHECKOUT", err)
        self.assertEqual(served, [])

    def test_a_bad_port_exits_1_with_one_line_and_starts_no_server(self):
        for port in ("80", "1023", "99999", "65536", "abc", "", "-1", "8420 ", "８４２０", "1e4"):
            with self.subTest(port=port):
                code, err, served = self.run_main(["serve"], {"FELL_SOURCE": "sample", "FELL_PORT": port})
                self.assertEqual(code, 1)
                self.assertEqual(err.count("\n"), 1)
                self.assertIn("FELL_PORT", err)
                self.assertEqual(served, [])

    def test_the_port_limits_are_1024_and_65535(self):
        self.assertEqual(port_of({"FELL_PORT": "1024"}), (1024, None))
        self.assertEqual(port_of({"FELL_PORT": "65535"}), (65535, None))
        self.assertEqual(port_of({}), (8420, None))

    def test_an_unset_source_exits_1_and_starts_no_server(self):
        code, err, served = self.run_main(["serve"], {})
        self.assertEqual(code, 1)
        self.assertIn("FELL_SOURCE", err)
        self.assertEqual(served, [])

    def test_a_port_that_cannot_be_listened_on_exits_1_with_one_line(self):
        def refuse(app, host, port):
            raise OSError(98, "Address already in use")

        code, err, _ = self.run_main(["serve"], {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}, run=refuse)
        self.assertEqual(code, 1)
        self.assertEqual(err.count("\n"), 1)
        self.assertIn("Address already in use", err)

    def test_the_home_checkout_is_ignored_for_the_sample(self):
        code, err, served = self.run_main(
            ["serve"], {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE), "FELL_HOME_CHECKOUT": "/not/a/folder"}
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(len(served), 1)


class TheStartOfServe(unittest.TestCase):
    def serve(self, env):
        started = []
        with mock.patch.object(shell_app, "start_poller", side_effect=lambda poll, stop: started.append(poll)), \
                mock.patch.object(shell_app, "start_cost_poller", side_effect=lambda poll, stop: started.append(poll)), \
                mock.patch.object(shell_app, "checkout_state", return_value=(None, None)), \
                mock.patch.object(shell_app, "run_command", return_value=(1, None)):
            code = main(["serve"], env, io.StringIO(), io.StringIO(), run=lambda *args: None)
        return code, started

    def test_the_poller_starts_for_home_only(self):
        _, home = self.serve({"FELL_SOURCE": "home", "FELL_HOME_CHECKOUT": "/a/checkout"})
        _, sample = self.serve({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)})
        self.assertEqual(len(home), 2)
        self.assertEqual(sample, [])

    def test_a_page_command_with_home_reads_once_and_starts_no_poller(self):
        started = []
        out = io.StringIO()
        with mock.patch.object(shell_app, "start_poller", side_effect=lambda *args: started.append(args)), \
                mock.patch.object(shell_app, "checkout_state", return_value=(None, None)), \
                mock.patch.object(shell_app, "run_command", return_value=(1, None)) as run:
            code = main(["page", "now"], {"FELL_SOURCE": "home", "FELL_HOME_CHECKOUT": "/a/checkout"}, out, io.StringIO())
        self.assertEqual(code, 0)
        self.assertEqual(started, [])
        self.assertEqual(run.call_count, 2)
        self.assertIn("No read to show yet", out.getvalue())


class ARequestStartsNoCommand(unittest.TestCase):
    def test_pages_and_a_missing_path_run_nothing(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}
        reads, now = shell_app._read_sample(env)
        client = create_app(8420, Kept(reads, ("abc1234", 0)), lambda: now).test_client()
        with mock.patch.object(shell_app, "run_command", side_effect=AssertionError("a command was started")), \
                mock.patch("fell.shell.checkout.run_command", side_effect=AssertionError("a command was started")):
            for path in ("/now", "/work", "/nope"):
                with self.subTest(path=path):
                    response = client.get(path, headers={"Host": "localhost:8420"})
                    self.assertIn(response.status_code, (200, 404))

    def test_the_clock_is_read_for_each_request(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}
        reads, now = shell_app._read_sample(env)
        clock = mock.Mock(side_effect=[now, now + 100000])
        client = create_app(8420, Kept(reads), clock).test_client()
        first = client.get("/now", headers={"Host": "localhost:8420"}).get_data(as_text=True)
        second = client.get("/now", headers={"Host": "localhost:8420"}).get_data(as_text=True)
        self.assertIn("read at 11:58, 1 min ago", first)
        self.assertIn("Work last read at 11:58", second)


class TheJsonIsTrustedAsDataOnly(unittest.TestCase):
    def test_the_kept_reads_are_not_changed_by_a_page(self):
        env = {"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}
        reads, now = shell_app._read_sample(env)
        kept = Kept(reads)
        before = json.dumps(kept.snapshot(), sort_keys=True)
        create_app(8420, kept, lambda: now).test_client().get("/work", headers={"Host": "localhost:8420"})
        self.assertEqual(json.dumps(kept.snapshot(), sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
