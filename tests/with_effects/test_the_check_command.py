"""`checks/all.sh` on a copy of the repository in a temporary folder: a stage that runs no tests
fails with its name (whatever unittest itself exits with), an argument is
refused, each listed Python gets a pass and a missing one is never skipped. The copy holds only
the package, the tests and the script, so it is small. Without the one-version flag the script makes
an environment with `uv` and installs Flask into it; those tests put a `uv` stand-in on `PATH` that
makes the environment from the interpreter it is given and records what it was asked, because a real
`uv venv` on a shell-script stand-in builds from the real interpreter. The last classes read the real
repository: the pinned requirements, the workflow, the version list and the stated minimum agree."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MINE = "%d.%d" % sys.version_info[:2]

# A `uv` that works without the network. `venv` makes a folder whose bin/python runs the interpreter
# it was given and marks STAND_IN_ENVIRONMENT; `pip install` records its arguments in $UV_STAND_IN_LOG and fails when
# $UV_STAND_IN_FAIL is found in the file of the environment's python; `python find` finds nothing.
UV_STAND_IN = r"""#!/bin/sh
sub=$1
shift
if [ "$sub" = python ]; then exit 1; fi
recorded="$sub $*"
python=
last=
while [ "$#" -gt 0 ]; do
    if [ "$1" = --python ]; then python=$2; fi
    last=$1
    shift
done
case "$sub" in
venv)
    echo "$python" >> "$UV_STAND_IN_LOG.venv"
    mkdir -p "$last/bin"
    printf '#!/bin/sh\nSTAND_IN_ENVIRONMENT=%s exec "%s" "$@"\n' "$last" "$python" > "$last/bin/python"
    chmod +x "$last/bin/python"
    ;;
pip)
    echo "$recorded" >> "$UV_STAND_IN_LOG"
    if [ -n "$UV_STAND_IN_FAIL" ] && grep -q "$UV_STAND_IN_FAIL" "$python"; then exit 1; fi
    ;;
*) exit 1 ;;
esac
"""


class CheckCommand(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.copy = Path(self.tmp.name) / "copy"
        self.copy.mkdir()
        ignore = shutil.ignore_patterns("__pycache__")
        for name in ("fell", "tests", "checks"):
            shutil.copytree(ROOT / name, self.copy / name, ignore=ignore)
        # The copy must not hold this file: a stage that ran the whole suite there would run it again.
        (self.copy / "tests" / "with_effects" / Path(__file__).name).unlink()
        # The running Python need not be one the repository lists.
        self.list_versions(MINE)
        uv_folder = Path(self.tmp.name) / "uv bin"
        uv_folder.mkdir()
        (uv_folder / "uv").write_text(UV_STAND_IN)
        (uv_folder / "uv").chmod(0o755)
        self.uv_folder = str(uv_folder)
        self.uv_log = Path(self.tmp.name) / "uv-calls.txt"
        self.scratch = Path(self.tmp.name) / "scratch"
        self.scratch.mkdir()

    def run_check(self, *args, one_python=True, path=None, python=None, extra=None):
        """Run the copy's script. Without the one-version flag the `uv` stand-in is first on PATH
        (`path=` is then the rest of it) and the run's temporary folder is `self.scratch`."""
        path = path or os.environ["PATH"]
        if not one_python:
            path = self.uv_folder + os.pathsep + path
        env = {"PATH": path, "PYTHON": python or sys.executable, "TMPDIR": str(self.scratch),
               "UV_STAND_IN_LOG": str(self.uv_log), **(extra or {})}
        if one_python:
            env["FELL_CHECK_ONE_PYTHON"] = "1"
        return subprocess.run(
            [str(self.copy / "checks" / "all.sh"), *args], cwd=self.copy, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

    def test_a_core_check_file_that_is_not_found_fails_the_core_stage(self):
        tests = self.copy / "tests" / "by_value"
        (tests / "test_the_core_has_no_effects.py").rename(tests / "the_core_has_no_effects.py")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("core: failed", done.stdout)
        self.assertIn("check: failed: core", done.stdout)

    def test_an_argument_is_refused_with_exit_3(self):
        done = self.run_check("--fix")
        self.assertEqual(done.returncode, 3)
        self.assertIn("usage", done.stdout)

    def list_versions(self, *versions):
        (self.copy / "checks" / "python-versions").write_text("".join(v + "\n" for v in versions))

    def small_suite(self, body):
        """Replace the copy's tests with the two named stage files, so a pass costs nothing. The
        effects folder holds one passing test, because a folder with no tests fails the run."""
        tests = self.copy / "tests" / "by_value"
        for folder in (tests, self.copy / "tests" / "with_effects"):
            shutil.rmtree(folder)
            folder.mkdir()
        (self.copy / "tests" / "with_effects" / "test_effects_placeholder.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"
        )
        for name in ("test_every_import_resolves.py", "test_the_core_has_no_effects.py"):
            (tests / name).write_text(
                "import os, unittest\n\n\nclass T(unittest.TestCase):\n"
                f"    def test_it(self):\n        {body}\n"
            )

    def stand_in(self, version):
        """A `pythonX.Y` that answers the version probe as that version, marks the tests it runs
        and otherwise is this interpreter."""
        bin_folder = Path(self.tmp.name) / "a bin"
        bin_folder.mkdir(exist_ok=True)
        script = bin_folder / f"python{version}"
        script.write_text(
            f'#!/bin/sh\nif [ "$1" = -c ]; then echo {version}; exit 0; fi\n'
            f'STAND_IN=1 exec "{sys.executable}" "$@"\n'
        )
        script.chmod(0o755)
        return f"{bin_folder}{os.pathsep}{os.environ['PATH']}"

    def test_each_other_listed_version_gets_a_pass_of_its_own(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.98", "3.99")
        self.stand_in("3.98")
        done = self.run_check(one_python=False, path=self.stand_in("3.99"))
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("tests on 3.98: passed", done.stdout)
        self.assertIn("tests on 3.99: passed", done.stdout)
        self.assertNotIn(f"tests on {MINE}", done.stdout)

    def test_a_failure_only_on_the_other_version_fails_the_check(self):
        self.small_suite("self.assertNotIn('STAND_IN', os.environ)")
        self.list_versions(MINE, "3.99")
        done = self.run_check(one_python=False, path=self.stand_in("3.99"))
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("check: failed: tests on 3.99", done.stdout)

    def test_a_listed_version_that_is_not_installed_stops_the_check_before_any_stage(self):
        self.list_versions(MINE, "3.99")
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("Python 3.99 is not installed", done.stdout)
        self.assertIn("uv python install 3.99", done.stdout)
        self.assertNotIn("passed", done.stdout)

    def test_a_job_for_one_version_says_the_others_were_not_run(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.99")
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("other listed versions: not run", done.stdout)

    def test_a_blank_version_list_stops_the_check(self):
        self.list_versions("   ")
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("missing or empty", done.stdout)

    def test_a_job_for_one_version_refuses_a_version_that_is_not_listed(self):
        self.list_versions("3.99")
        done = self.run_check()
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("does not list", done.stdout)


    def test_an_environment_is_made_and_flask_installed_with_hashes_for_each_listed_version(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.98")
        done = self.run_check(one_python=False, path=self.stand_in("3.98"))
        self.assertEqual(done.returncode, 0, done.stdout)
        installs = self.uv_log.read_text().splitlines()
        self.assertEqual(len(installs), 2, installs)
        requirements = str(self.copy / "checks" / "requirements.txt")
        for line in installs:
            self.assertTrue(line.startswith("pip install "), line)
            self.assertIn("--require-hashes", line)
            self.assertIn(f"-r {requirements}", line)
        self.assertEqual(sum(f"environment-{MINE}" in line for line in installs), 1)
        self.assertEqual(sum("environment-3.98" in line for line in installs), 1)

    def test_uv_missing_without_the_one_version_flag_stops_the_check_with_one_line(self):
        tools = Path(self.tmp.name) / "tools"
        tools.mkdir()
        for name in ("sh", "dirname", "timeout", "mktemp", "sed", "tail", "tr", "cat", "rm"):
            (tools / name).symlink_to(shutil.which(name))
        done = subprocess.run(
            [str(self.copy / "checks" / "all.sh")], cwd=self.copy, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, env={"PATH": str(tools), "PYTHON": sys.executable},
        )
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(done.stdout.count("\n"), 1, done.stdout)
        self.assertIn("check: could not run: uv is not installed", done.stdout)
        self.assertNotIn("passed", done.stdout)

    def test_a_failed_install_stops_the_check_before_any_stage_naming_the_version(self):
        self.small_suite("pass")
        self.list_versions(MINE, "3.98")
        done = self.run_check(one_python=False, path=self.stand_in("3.98"), extra={"UV_STAND_IN_FAIL": "python3.98"})
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(done.stdout.count("\n"), 1, done.stdout)
        self.assertTrue(
            done.stdout.startswith("check: could not run: Flask could not be installed for Python 3.98 ("),
            done.stdout,
        )
        self.assertIn("checks/requirements.txt", done.stdout)
        self.assertNotIn("passed", done.stdout)

    def test_a_failed_install_for_the_first_python_names_its_version(self):
        self.small_suite("pass")
        done = self.run_check(one_python=False, extra={"UV_STAND_IN_FAIL": "python"})
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn(f"Flask could not be installed for Python {MINE} (", done.stdout)

    def test_what_uv_prints_does_not_reach_the_checks_output(self):
        self.small_suite("pass")
        noisy = Path(self.uv_folder) / "uv"
        noisy.write_text(UV_STAND_IN.replace('sub=$1\n', 'echo "NOISE from uv"\necho "NOISE on stderr" >&2\nsub=$1\n', 1))
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertNotIn("NOISE", done.stdout)

    def test_the_check_leaves_nothing_behind_when_it_passes_or_stops(self):
        self.small_suite("pass")
        self.assertEqual(self.run_check(one_python=False).returncode, 0)
        self.assertEqual(list(self.scratch.iterdir()), [])
        done = self.run_check(one_python=False, extra={"UV_STAND_IN_FAIL": "python"})
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.small_suite("self.fail('no')")
        self.assertEqual(self.run_check(one_python=False).returncode, 1)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_the_stages_run_in_the_environment_made_for_python(self):
        self.small_suite("self.assertIn('environment-', os.environ.get('STAND_IN_ENVIRONMENT', ''))")
        done = self.run_check(one_python=False)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.small_suite("self.assertNotIn('STAND_IN_ENVIRONMENT', os.environ)")
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_a_python_without_flask_in_the_one_version_mode_stops_the_check_with_the_pip_line(self):
        no_flask = Path(self.tmp.name) / "no flask python"
        no_flask.write_text(
            '#!/bin/sh\nif [ "$2" = "import flask" ]; then exit 1; fi\n'
            f'exec "{sys.executable}" "$@"\n'
        )
        no_flask.chmod(0o755)
        done = self.run_check(python=str(no_flask))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertEqual(
            done.stdout,
            f"check: could not run: Flask is not installed for {no_flask}; run: {no_flask} -m pip install --require-hashes -r checks/requirements.txt\n",
        )

    def test_the_one_version_mode_makes_no_environment_and_runs_without_uv(self):
        self.small_suite("pass")
        done = self.run_check()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertFalse(self.uv_log.exists())
        self.assertNotIn("other listed versions", done.stdout)

    def test_a_stage_that_runs_no_tests_still_fails_by_name(self):
        tests = self.copy / "tests" / "by_value"
        (tests / "test_every_import_resolves.py").write_text("")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("imports: failed", done.stdout)
        self.assertIn("check: failed: imports", done.stdout)

    def add(self, folder, name, source):
        """Write one test file into the copy's `tests/<folder>/`."""
        (self.copy / "tests" / folder / name).write_text(source)

    def case(self, body, imports="", setup=""):
        """A test file with one test whose body is `body`."""
        return f"import unittest\n{imports}\n\n\nclass T(unittest.TestCase):\n{setup}    def test_it(self):\n        {body}\n"

    BUSY_WAIT = "import time\nend = time.process_time() + 3.2\nwhile time.process_time() < end:\n    pass\n"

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

    FAILING = "self.fail('no')"
    STARTS_A_PROCESS = "subprocess.run(['true'])"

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


class TheRequirementsFileIsPinnedWithHashes(unittest.TestCase):
    def setUp(self):
        self.lines = (ROOT / "checks" / "requirements.txt").read_text().splitlines()

    def test_every_requirement_is_an_exact_version_followed_by_hashes(self):
        requirements = []
        for number, line in enumerate(self.lines):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("--hash=sha256:"):
                self.assertTrue(re.fullmatch(r"    --hash=sha256:[0-9a-f]{64}( \\)?", line), line)
                continue
            self.assertTrue(re.fullmatch(r"[a-z0-9][a-z0-9._-]*==[0-9][0-9a-z.]* \\", line), line)
            requirements.append(line.split("==")[0])
            self.assertTrue(self.lines[number + 1].startswith("    --hash=sha256:"), line)
        self.assertIn("flask", requirements)
        self.assertEqual(requirements, sorted(requirements))

    def test_no_index_editable_or_address_line_is_in_it(self):
        for line in self.lines:
            body = line.strip()
            if body.startswith("#"):
                continue
            for banned in ("--index-url", "--extra-index-url", "--find-links", "-e ", "git+", "http"):
                self.assertNotIn(banned, body, line)

    def test_the_project_names_flask_as_its_dependency(self):
        project = (ROOT / "pyproject.toml").read_text()
        self.assertIn('dependencies = ["flask>=3.1.3,<4"]', project)


class OnePlaceNamesTheVersions(unittest.TestCase):
    def setUp(self):
        self.versions = (ROOT / "checks" / "python-versions").read_text().split()

    def test_the_workflow_takes_its_versions_from_the_file_and_names_none(self):
        workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text()
        self.assertIn('open("checks/python-versions")', workflow)
        self.assertIn("python: ${{ fromJSON(needs.versions.outputs.list) }}", workflow)
        named = re.findall(r"python-version:\s*(.+)", workflow)
        self.assertEqual(named, ["${{ matrix.python }}"])
        self.assertEqual(re.findall(r"\b3\.\d+", workflow), [])

    def test_the_workflow_installs_the_pinned_requirements_before_it_runs_the_check(self):
        workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text()
        installs = [m.start() for m in re.finditer(r"python -m pip install --require-hashes -r checks/requirements\.txt", workflow)]
        runs = [m.start() for m in re.finditer(r"run: \./checks/all\.sh", workflow)]
        self.assertEqual(len(installs), 1)
        self.assertEqual(len(runs), 1)
        self.assertLess(installs[0], runs[0])

    def test_the_stated_minimum_and_the_readme_agree_with_the_file(self):
        floor = self.versions[0]
        self.assertIn(f'requires-python = ">={floor}"', (ROOT / "pyproject.toml").read_text())
        script = (ROOT / "checks" / "all.sh").read_text()
        self.assertIn(f"sys.version_info >= ({floor.replace('.', ', ')})", script)
        stated = re.findall(r"Python (\d+\.\d+) or later", (ROOT / "README.md").read_text())
        self.assertEqual(stated, [floor])


if __name__ == "__main__":
    unittest.main()
