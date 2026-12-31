"""`checks/all.sh` on a copy of the repository (`check_copy.py`): a stage that runs no tests
fails with its name (whatever unittest itself exits with), and each test file's CPU time is printed
and held to its limit. A bare Python name is resolved to its full path for the first environment."""

import os
import sys
from pathlib import Path

from check_copy import CheckCopy


class CheckCommandTimeRules(CheckCopy):
    def test_a_stage_that_runs_no_tests_still_fails_by_name(self):
        tests = self.copy / "tests" / "by_value"
        (tests / "test_every_import_resolves.py").write_text('"""A module with no tests."""\n')
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("imports: failed", done.stdout)
        self.assertIn("check: failed: imports", done.stdout)

    def test_the_check_prints_a_time_line_for_each_test_file(self):
        self.small_suite("pass")
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        lines = [line for line in done.stdout.splitlines() if line.startswith("time: ")]
        files = sorted(path.relative_to(self.copy).as_posix() for path in (self.copy / "tests").glob("*/test_*.py"))
        self.assertEqual(len(lines), len(files), done.stdout)
        for line in lines:
            self.assertRegex(line, r"^time: tests/(by_value|with_effects)/test_[a-z_]+\.py [0-9]+\.[0-9]{2} s$")
        self.assertEqual([line.split()[1] for line in lines], files)

    def test_a_by_value_file_over_three_cpu_seconds_fails_the_tests_stage_by_name(self):
        self.small_suite("pass")
        self.add("by_value", "test_busy.py", f"import unittest\n{self.BUSY_WAIT}\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)
        slow = [line for line in done.stdout.splitlines() if line.startswith("slow: ")]
        self.assertEqual(len(slow), 1, done.stdout)
        self.assertIn("tests/by_value/test_busy.py took ", slow[0])
        self.assertIn("the limit is 3.0 s", slow[0])
        self.assertTrue(any(line.startswith("time: tests/by_value/test_busy.py ") for line in done.stdout.splitlines()))

    def test_an_effects_file_busy_in_a_child_passes_and_its_time_counts_the_child(self):
        self.small_suite("pass")
        source = self.case(
            f"subprocess.run([sys.executable, '-c', {self.BUSY_WAIT!r}], check=True)", imports="import subprocess\nimport sys",
        )
        self.add("with_effects", "test_child_busy.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        line = next((l for l in done.stdout.splitlines() if l.startswith("time: tests/with_effects/test_child_busy.py ")), None)
        self.assertIsNotNone(line, done.stdout)
        self.assertGreaterEqual(float(line.split()[2]), 3.0, line)

    def test_the_teardown_time_of_the_last_file_of_a_folder_counts_against_that_file(self):
        """Red on a runner that charges only a file's own run: the last module's teardown runs after it.
        The copy's by-value limit is lowered to 0.3 s, so the teardown need not burn 3 s."""
        self.small_suite("pass")
        runner = self.copy / "checks" / "run_tests.py"
        text = runner.read_text()
        self.assertIn('"tests/by_value": 3.0', text)
        runner.write_text(text.replace('"tests/by_value": 3.0', '"tests/by_value": 0.3'))
        wait = self.BUSY_WAIT.replace("3.2", "0.6").replace("\n", "\n    ")
        source = (
            f"import unittest\n\n\ndef tearDownModule():\n    {wait}\n\n"
            "class T(unittest.TestCase):\n    def test_it(self):\n        pass\n"
        )
        self.add("by_value", "test_zz_last.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        slow = [line for line in done.stdout.splitlines() if line.startswith("slow: ")]
        self.assertEqual(len(slow), 1, done.stdout)
        self.assertIn("tests/by_value/test_zz_last.py took ", slow[0])

    def test_a_bare_python_name_is_resolved_to_its_full_path_for_the_first_environment(self):
        """The first pass runs on the interpreter `$PYTHON` names, not on what `uv` finds for a word.
        Red on the base, which passes the bare name on to `uv venv --python`."""
        self.small_suite("pass")
        folder = Path(self.tmp.name) / "named python"
        folder.mkdir()
        (folder / "fellpython").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        (folder / "fellpython").chmod(0o755)
        done = self.run_check(one_python=False, python="fellpython", path=str(folder) + os.pathsep + os.environ["PATH"])
        self.assertEqual(done.returncode, 0, done.stdout)
        recorded = Path(str(self.uv_log) + ".venv").read_text().splitlines()
        self.assertEqual(recorded, [str(folder / "fellpython")])
