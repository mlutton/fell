"""Tests of `fell.shell.checkout.checkout_state` on real temporary repositories: the short commit of
`HEAD`, and how far `origin/main` is ahead of it as last fetched. Each repository is made with
`--initial-branch=main` (the git environment's default is `master`) and the environment that
`git_environment` makes, as `CODING_STANDARDS.md` requires of a test that starts a process."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fell.core import environment
from fell.core.screens import checkout_line
from fell.shell.checkout import checkout_state

ENV = {
    **environment.git_environment(os.environ, os.devnull),
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
}


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), *args], env=ENV, capture_output=True, text=True, check=True)
    return done.stdout.strip()


def commit(folder, name):
    (Path(folder) / name).write_text(name, encoding="utf-8")
    git(folder, "add", name)
    git(folder, "-c", "commit.gpgsign=false", "commit", "-q", "-m", name)


class CheckoutState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.origin, self.clone, self.other = base / "origin.git", base / "clone", base / "other"
        subprocess.run(["git", "init", "-q", "--bare", "--initial-branch=main", str(self.origin)], env=ENV, check=True)
        for folder in (self.clone, self.other):
            subprocess.run(["git", "clone", "-q", str(self.origin), str(folder)], env=ENV, check=True, capture_output=True)
            git(folder, "checkout", "-q", "-B", "main")
        commit(self.clone, "first")
        git(self.clone, "push", "-q", "origin", "main")
        git(self.clone, "fetch", "-q", "origin")
        git(self.clone, "branch", "-q", "--set-upstream-to=origin/main", "main")

    def test_level_with_origin_is_the_short_head_and_zero(self):
        commit_text, behind = checkout_state(str(self.clone))
        self.assertEqual(commit_text, git(self.clone, "rev-parse", "--short", "HEAD"))
        self.assertEqual(behind, 0)

    def test_two_commits_pushed_from_another_clone_and_fetched_are_two_behind(self):
        git(self.other, "pull", "-q", "origin", "main")
        commit(self.other, "second")
        commit(self.other, "third")
        git(self.other, "push", "-q", "origin", "main")
        self.assertEqual(checkout_state(str(self.clone))[1], 0)  # not fetched yet: no fetch is made
        git(self.clone, "fetch", "-q", "origin")
        self.assertEqual(checkout_state(str(self.clone))[1], 2)

    def test_no_origin_main_ref_gives_a_commit_and_no_count(self):
        git(self.clone, "update-ref", "-d", "refs/remotes/origin/main")
        commit_text, behind = checkout_state(str(self.clone))
        self.assertEqual(commit_text, git(self.clone, "rev-parse", "--short", "HEAD"))
        self.assertIsNone(behind)

    def test_a_folder_that_is_not_a_repository_gives_nothing(self):
        plain = Path(self.tmp.name) / "plain"
        plain.mkdir()
        self.assertEqual(checkout_state(str(plain)), (None, None))
        self.assertEqual(checkout_state(str(plain / "missing")), (None, None))

    def test_the_commit_has_no_newline_so_the_line_accepts_it(self):
        commit_text, behind = checkout_state(str(self.clone))
        self.assertNotIn("\n", commit_text)
        self.assertEqual(
            checkout_line(commit_text, behind), f"Home checkout at {commit_text}, level with origin/main as last fetched"
        )

    def test_the_callers_git_variables_do_not_reach_the_reads(self):
        elsewhere = Path(self.tmp.name) / "plain2"
        elsewhere.mkdir()
        aimed = {"GIT_DIR": str(self.clone / ".git"), "GIT_WORK_TREE": str(self.clone)}
        with mock.patch.dict(os.environ, aimed):
            self.assertEqual(checkout_state(str(elsewhere)), (None, None))


class WhatTheCommandsPrint(unittest.TestCase):
    def state_when(self, *results):
        with mock.patch("fell.shell.checkout.run_command", side_effect=list(results)):
            return checkout_state("a-folder")

    def test_text_that_is_not_a_count_gives_no_count(self):
        for text in ("two\n", "-1\n", "2.0\n", "\u0662\n", "", "\n", "1 2\n"):
            with self.subTest(text=text):
                self.assertEqual(self.state_when((0, "abc1234\n"), (0, text)), ("abc1234", None))

    def test_a_failed_command_or_no_text_gives_nothing_for_that_part(self):
        self.assertEqual(self.state_when((128, ""), (0, "3\n")), (None, 3))
        self.assertEqual(self.state_when((0, None), (1, "3\n")), (None, None))
        self.assertEqual(self.state_when((0, "\n"), (0, "3\n")), (None, 3))

    def test_each_command_is_given_the_folder_and_an_environment(self):
        with mock.patch("fell.shell.checkout.run_command", return_value=(0, "1\n")) as run:
            checkout_state("a-folder")
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [("git", "-C", "a-folder", "rev-parse", "--short", "HEAD"), ("git", "-C", "a-folder", "rev-list", "--count", "HEAD..origin/main")],
        )
        for call in run.call_args_list:
            self.assertNotIn("GIT_DIR", call.kwargs["env"])
            self.assertEqual(call.kwargs["env"]["GIT_CONFIG_GLOBAL"], os.devnull)


if __name__ == "__main__":
    unittest.main()
