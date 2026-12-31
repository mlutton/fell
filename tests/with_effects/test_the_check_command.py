"""`checks/all.sh` on a copy of the repository (`check_copy.py`): an argument is refused, each
listed Python gets a pass and a missing one is never skipped. The last classes read the real
repository: the pinned requirements, the workflow, the version list and the stated minimum agree."""

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from check_copy import MINE, ROOT, UV_STAND_IN, CheckCopy, ruff_for_the_copy


class CheckCommand(CheckCopy):
    def test_a_shell_true_call_fails_the_lint_stage(self):
        self.small_suite("pass")
        self.add("by_value", "test_shell.py", "import subprocess\n\ndef run():\n    subprocess.run('true', shell=True)\n")
        done = self.run_check()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("S602", done.stdout)
        self.assertTrue(done.stdout.endswith("check: failed: lint\n"), done.stdout)

    def test_a_missing_ruff_stops_the_check_with_exit_2(self):
        self.small_suite("pass")
        done = self.run_check(extra={"RUFF": "./missing-ruff"})
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertTrue(done.stdout.startswith("check: could not run: lint:"), done.stdout)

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
            self.assertIn("--compile-bytecode", line)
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


class TheCopyIsGivenAnAbsoluteRuff(unittest.TestCase):
    def test_each_way_of_naming_ruff(self):
        for environ, on_path, given in (
            ({"RUFF": "/opt/ruff"}, None, "/opt/ruff"),
            ({"RUFF": "bin/ruff"}, None, "/repo/bin/ruff"),
            ({}, "/opt/ruff", "/opt/ruff"),
            ({}, "bin/ruff", "/repo/bin/ruff"),
            ({"RUFF": ""}, "/opt/ruff", ""),
            ({}, None, ""),
        ):
            with self.subTest(environ=environ, on_path=on_path):
                self.assertEqual(ruff_for_the_copy(environ, on_path, Path("/repo")), given)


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

    def test_the_workflow_installs_pinned_ruff_before_it_runs_the_check(self):
        requirements = ROOT / "requirements-dev.txt"
        self.assertTrue(requirements.is_file())
        self.assertIn("ruff==0.14.10", requirements.read_text().splitlines())
        workflow = (ROOT / ".github" / "workflows" / "check.yml").read_text()
        installs = [m.start() for m in re.finditer(r"run: python -m pip install -r requirements-dev\.txt", workflow)]
        runs = [m.start() for m in re.finditer(r"run: \./checks/all\.sh", workflow)]
        self.assertEqual(len(installs), 1)
        self.assertEqual(len(runs), 1)
        self.assertLess(installs[0], runs[0])


if __name__ == "__main__":
    unittest.main()
