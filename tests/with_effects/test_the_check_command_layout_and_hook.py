"""`checks/all.sh` on a copy of the repository (`check_copy.py`): failing and unloadable files,
plain-name imports, what the runner loads, how it tears down, and the by-value audit hook."""

import os
import subprocess
import sys

from check_copy import CheckCopy


class CheckCommandLayoutAndHook(CheckCopy):
    def test_a_failing_file_in_the_effects_folder_fails_the_tests_stage(self):
        self.small_suite("pass")
        self.add("with_effects", "test_bad.py", self.case(self.FAILING))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("tests: failed", done.stdout)
        self.assertIn("check: failed: tests", done.stdout)

    def test_an_effects_folder_with_no_tests_fails_the_tests_stage_naming_it(self):
        self.small_suite("pass")
        (self.copy / "tests" / "with_effects" / "test_effects_placeholder.py").unlink()
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)
        self.assertIn("tests/with_effects has no tests", done.stdout)

    def test_a_failing_by_value_file_fails_even_when_the_effects_folder_passes(self):
        """Regression: green on the base's `all.sh`, which already failed on a failing by-value file."""
        self.small_suite("pass")
        self.add("by_value", "test_bad.py", self.case(self.FAILING))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)

    def test_a_file_that_fails_to_import_fails_the_tests_stage_by_name(self):
        """Regression: green on the base, where `unittest discover` also failed an import error by name."""
        self.small_suite("pass")
        self.add("by_value", "test_broken.py", "import a_module_that_is_not_there\n")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)
        self.assertIn("tests/by_value/test_broken.py", done.stdout)

    def test_two_files_of_one_name_in_the_two_folders_fail_the_run(self):
        self.small_suite("pass")
        self.add("by_value", "test_same.py", self.case("pass"))
        self.add("with_effects", "test_same.py", self.case("pass"))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("test_same.py is in both folders", done.stdout)

    def test_a_by_value_file_may_import_its_fixtures_and_the_package_by_plain_name(self):
        """Regression: green on the base, where plain `unittest discover` imported the same names."""
        self.small_suite("pass")
        self.add("by_value", "sample_fixtures.py", "VALUE = 1\n")
        self.add("by_value", "test_uses_both.py", self.case("self.assertEqual(sample_fixtures.VALUE, 1)", "import sample_fixtures\nimport fell.core\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_by_value_file_cannot_import_a_file_of_the_effects_folder_by_plain_name(self):
        """Pins that the effects folder is not on the path while by-value files load; green on the base for the
        other reason that its stage never looked at that folder."""
        self.small_suite("pass")
        self.add("by_value", "test_reaches.py", self.case("pass", "import test_effects_placeholder\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("tests/by_value/test_reaches.py", done.stdout)

    def test_a_by_value_file_that_imports_the_effects_folder_as_a_namespace_package_still_resolves(self):
        """Known gap, pinned: the runner keeps the effects folder off `sys.path` for plain names only,
        so `tests.with_effects.<file>` resolves from the repository root. The hook still judges what runs."""
        self.small_suite("pass")
        self.add("by_value", "test_namespace.py", self.case("pass", "import tests.with_effects.test_effects_placeholder\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_test_file_the_runner_does_not_load_fails_the_run_naming_it(self):
        """The base's `unittest discover` ran `test*.py` files in a sub-package, in a linked folder and
        under names like `testX.py`; the runner loads only `tests/<folder>/test_*.py`, so each other
        form fails the run, naming the path."""
        self.small_suite("pass")
        by_value = self.copy / "tests" / "by_value"
        (by_value / "sub").mkdir()
        self.add("by_value", "sub/__init__.py", "")
        self.add("by_value", "sub/test_deep.py", self.case(self.FAILING))
        (by_value / "linked").symlink_to(by_value / "sub", target_is_directory=True)
        (by_value / "pkg").mkdir()
        self.add("by_value", "pkg/__init__.py", self.case(self.STARTS_A_PROCESS, "import subprocess\n"))
        self.add("by_value", "testshort.py", self.case(self.FAILING))
        (self.copy / "tests" / "third").mkdir()
        self.add("third", "test_elsewhere.py", self.case(self.FAILING))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        for name in ("tests/by_value/sub", "tests/by_value/linked", "tests/by_value/pkg",
                     "tests/by_value/testshort.py", "tests/third"):
            self.assertIn(f"{name} is not loaded", done.stdout)

    def test_a_load_tests_function_that_depends_on_the_pattern_is_given_the_discover_pattern(self):
        """`unittest discover` passes `test*.py` to a module's `load_tests`; the runner passes the same, so a
        file whose `load_tests` returns its tests only for that pattern still runs them (and fails)."""
        self.small_suite("pass")
        source = (
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        self.fail('no')\n\n\n"
            "def load_tests(loader, tests, pattern):\n    return tests if pattern == 'test*.py' else unittest.TestSuite()\n"
        )
        self.add("by_value", "test_lt.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)

    def test_a_warning_that_unittest_discover_would_show_fails_a_test_that_asserts_there_is_none(self):
        """`python -m unittest` sets the warnings filter to `default`; a test that records warnings and
        asserts none was raised fails there, and must fail under the runner too."""
        self.small_suite("pass")
        source = (
            "import unittest\nimport warnings\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n"
            "        with warnings.catch_warnings(record=True) as caught:\n"
            "            warnings.warn('old', DeprecationWarning)\n"
            "        self.assertEqual(caught, [])\n"
        )
        self.add("by_value", "test_warns.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)

    def test_a_class_and_a_module_are_torn_down_once_each_across_files(self):
        """`unittest discover` tears a class and a module down once; run per file on one result, a file's
        last class and module were torn down a second time at the next file's first test."""
        self.small_suite("pass")
        source = (
            "import unittest\n\nTORN = []\n\n\ndef tearDownModule():\n    assert not TORN\n    TORN.append(1)\n\n\n"
            "class T(unittest.TestCase):\n    torn = False\n\n    def test_it(self):\n        pass\n\n"
            "    @classmethod\n    def tearDownClass(cls):\n        assert not cls.torn\n        cls.torn = True\n"
        )
        for name in ("test_a.py", "test_b.py"):
            self.add("by_value", name, source)
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_the_last_by_value_class_and_module_are_torn_down_once_before_the_effects_folder_runs(self):
        """Run as two top-level suites on one result, the last by-value class and module were torn down a
        second time at the first effects test; `unittest discover` tears each down once."""
        self.small_suite("pass")
        (self.copy / "tests" / "with_effects" / "test_effects_placeholder.py").unlink()
        source = (
            "import unittest\n\nTORN = []\n\n\ndef tearDownModule():\n    assert not TORN\n    TORN.append(1)\n\n\n"
            "class T(unittest.TestCase):\n    torn = False\n\n    def test_it(self):\n        pass\n\n"
            "    @classmethod\n    def tearDownClass(cls):\n        assert not cls.torn\n        cls.torn = True\n"
        )
        self.add("by_value", "test_zz_last.py", source)
        self.add("with_effects", "test_first.py", self.case("pass"))
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_an_effect_in_the_last_by_value_teardown_is_refused(self):
        """The last by-value class and module are torn down when the by-value folder ends, still in the
        by-value phase; an effect there is refused, naming the file and `(outside a test)`."""
        self.small_suite("pass")
        source = (
            "import socket\nimport time\nimport unittest\n\n\ndef tearDownModule():\n    socket.socket().close()\n\n\n"
            "class T(unittest.TestCase):\n    def test_it(self):\n        pass\n\n"
            "    @classmethod\n    def tearDownClass(cls):\n        time.sleep(0.01)\n"
        )
        self.add("by_value", "test_zz_last.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        refusals = [line for line in done.stdout.splitlines() if line.startswith("tests/") and "goes in tests/with_effects/" in line]
        self.assertEqual(sorted(line.split(": ")[2] for line in refusals), ["socket.__new__", "time.sleep"], refusals)
        for line in refusals:
            self.assertIn("tests/by_value/test_zz_last.py: (outside a test)", line)

    def test_a_filter_a_module_sets_at_import_does_not_beat_the_one_the_run_sets(self):
        """`python -m unittest` sets its warnings filter after the files are imported, so a module's own
        `simplefilter("error")` at import does not make a warning in a test an error there."""
        self.small_suite("pass")
        source = (
            "import unittest\nimport warnings\n\nwarnings.simplefilter('error')\n\n\n"
            "class T(unittest.TestCase):\n    def test_it(self):\n        warnings.warn('old', DeprecationWarning)\n"
        )
        self.add("by_value", "test_filter.py", source)
        self.add("with_effects", "test_filter_effects.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_package_named_like_the_cache_folder_fails_the_runner_naming_it(self):
        """`unittest discover` imports `tests/by_value/__pycache__/__init__.py` as a package and runs its
        tests (the `imports` stage does too, unhooked, so the runner is run on its own here)."""
        self.small_suite("pass")
        (self.copy / "tests" / "by_value" / "__pycache__").mkdir()
        self.add("by_value", "__pycache__/__init__.py", self.case(self.FAILING))
        done = subprocess.run(
            [sys.executable, "-B", str(self.copy / "checks" / "run_tests.py")], cwd=self.copy,
            env={"PATH": os.environ["PATH"]}, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("tests/by_value/__pycache__/__init__.py is not loaded", done.stdout)

    def test_a_by_value_test_that_starts_a_process_fails_the_stage_naming_file_test_and_event(self):
        self.small_suite("pass")
        self.add("by_value", "test_starts.py", self.case(self.STARTS_A_PROCESS, "import subprocess\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)
        self.assertRegex(
            done.stdout,
            r"tests/by_value/test_starts\.py: test_starts\.T\.test_it\b.*: subprocess\.Popen: a test with this effect goes in tests/with_effects/",
        )

    def test_a_test_that_swallows_the_refusal_still_fails_the_run(self):
        self.small_suite("pass")
        body = "try:\n            subprocess.run(['true'])\n        except BaseException:\n            pass"
        self.add("by_value", "test_swallows.py", self.case(body, "import subprocess\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests", done.stdout)
        self.assertRegex(done.stdout, r"tests/by_value/test_swallows\.py: test_swallows\.T\.test_it\b.*: subprocess\.Popen")

    def test_the_hook_acts_only_in_the_by_value_phase(self):
        """Green on the base, which never ran the effects folder; it is red on a runner that leaves the hook
        on for every file."""
        self.small_suite("pass")
        self.add("with_effects", "test_starts.py", self.case(self.STARTS_A_PROCESS, "import subprocess\n"))
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("goes in tests/with_effects/", done.stdout)

    def test_an_effect_outside_a_test_is_named_as_such(self):
        self.small_suite("pass")
        source = (
            "import subprocess\nimport unittest\n\n\n"
            "class First(unittest.TestCase):\n    def test_first(self):\n        pass\n\n\n"
            "class Second(unittest.TestCase):\n    @classmethod\n    def setUpClass(cls):\n"
            "        subprocess.run(['true'])\n\n    def test_second(self):\n        pass\n"
        )
        self.add("by_value", "test_outside.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        refusals = [line for line in done.stdout.splitlines() if line.startswith("tests/") and "goes in tests/with_effects/" in line]
        self.assertEqual(len(refusals), 1, refusals)
        self.assertIn("tests/by_value/test_outside.py", refusals[0])
        self.assertIn("subprocess.Popen", refusals[0])
        self.assertIn("(outside a test)", refusals[0])
        self.assertNotIn("test_first", refusals[0])

    def test_the_known_gaps_pass_the_stage(self):
        """Pins what the hook does not see: each of these raises no audit event, so a by-value file
        with them passes. The runner's docstring lists the same gaps."""
        source = (
            "import faulthandler, importlib, os, select, signal, sys, threading, unittest\n"
            "from pathlib import Path\n\n\n"
            "class Gaps(unittest.TestCase):\n"
            "    def test_a_faulthandler_timer(self):\n"
            "        faulthandler.dump_traceback_later(600)\n        faulthandler.cancel_dump_traceback_later()\n\n"
            "    def test_a_pipe_written_then_read(self):\n"
            "        read, write = os.pipe()\n        os.write(write, b'x')\n"
            "        self.assertEqual(os.read(read, 1), b'x')\n        os.close(read)\n        os.close(write)\n\n"
            "    def test_an_import_alone(self):\n        importlib.import_module('werkzeug.serving')\n\n"
            "    def test_waits_with_a_timeout(self):\n"
            "        threading.Event().wait(0.01)\n        select.select([], [], [], 0.01)\n\n"
            "    def test_a_lock_with_a_timeout(self):\n"
            "        lock = threading.Lock()\n        lock.acquire()\n        self.assertFalse(lock.acquire(timeout=0.01))\n\n"
            "    def test_signal_timers(self):\n"
            "        signal.setitimer(signal.ITIMER_REAL, 600)\n        signal.setitimer(signal.ITIMER_REAL, 0)\n"
            "        signal.alarm(600)\n        signal.alarm(0)\n\n"
            "    def test_a_signal_to_its_own_process(self):\n"
            "        seen = []\n        previous = signal.signal(signal.SIGUSR1, lambda number, frame: seen.append(number))\n"
            "        self.addCleanup(signal.signal, signal.SIGUSR1, previous)\n"
            "        signal.raise_signal(signal.SIGUSR1)\n        self.assertEqual(seen, [signal.SIGUSR1])\n\n"
            "    def test_a_file_written_outside_a_temporary_folder(self):\n"
            "        path = Path(__file__).with_name('written_here.txt')\n        path.write_text('x')\n        path.unlink()\n\n"
            "    def test_a_process_registered_to_start_at_exit(self):\n"
            "        import atexit, subprocess\n        atexit.register(subprocess.run, ['true'])\n"
        )
        self.small_suite("pass")
        self.add("by_value", "test_gaps.py", source)
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("goes in tests/with_effects/", done.stdout)
