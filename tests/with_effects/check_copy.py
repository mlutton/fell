"""What the three `test_the_check_command*.py` files share: a copy of the repository in a
temporary Git work tree, on which `checks/all.sh` is run. The copy holds only the package, the tests,
the check scripts and the Ruff settings, so it is small. Without the one-version flag the script makes an environment with `uv`
and installs Flask into it; those tests put a `uv` stand-in on `PATH` that makes the environment
from the interpreter it is given and records what it was asked, because a real `uv venv` on a
shell-script stand-in builds from the real interpreter. It holds no test case."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fell.core import environment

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


def ruff_for_the_copy(named, on_path, root):
    """The Ruff a copy is given, as an absolute path: `named` (`RUFF`) when set, else `on_path`,
    the one found on `PATH`. The copy runs from its own folder, where a relative name would find nothing."""
    found = on_path if named is None else named
    return str(root / found) if found else ""


class CheckCopy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.copy = Path(self.tmp.name) / "copy"
        self.copy.mkdir()
        ignore = shutil.ignore_patterns("__pycache__")
        for name in ("fell", "tests", "checks"):
            shutil.copytree(ROOT / name, self.copy / name, ignore=ignore)
        shutil.copyfile(ROOT / "ruff-shared.toml", self.copy / "ruff-shared.toml")
        subprocess.run(
            ["git", "init", "--quiet"], cwd=self.copy, check=True,
            env=environment.git_environment(os.environ, os.devnull),
        )
        # The copy must not hold these files: a stage that ran the whole suite there would run them again.
        for name in ("test_the_check_command.py", "test_the_check_command_time_rules.py",
                     "test_the_check_command_layout_and_hook.py"):
            (self.copy / "tests" / "with_effects" / name).unlink()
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
               "UV_STAND_IN_LOG": str(self.uv_log)}
        env["RUFF"] = ruff_for_the_copy(os.environ.get("RUFF"), shutil.which("ruff"), ROOT)
        env.update(extra or {})
        if one_python:
            env["FELL_CHECK_ONE_PYTHON"] = "1"
        return subprocess.run(
            [str(self.copy / "checks" / "all.sh"), *args], cwd=self.copy, env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )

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
            '"""A passing effects test."""\n\n'
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n"
        )
        for name in ("test_every_import_resolves.py", "test_the_core_has_no_effects.py"):
            (tests / name).write_text(
                '"""A stand-in for a by-value check."""\n\n'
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

    def add(self, folder, name, source):
        """Write one test file into the copy's `tests/<folder>/`."""
        (self.copy / "tests" / folder / name).write_text('"""A check-command test fixture."""\n\n' + source)

    def case(self, body, imports="", setup=""):
        """A test file with one test whose body is `body`."""
        return f"import unittest\n{imports}\n\n\nclass T(unittest.TestCase):\n{setup}    def test_it(self):\n        {body}\n"

    BUSY_WAIT = "import time\nend = time.process_time() + 3.2\nwhile time.process_time() < end:\n    pass\n"
    FAILING = "self.fail('no')"
    STARTS_A_PROCESS = "subprocess.run(['true'])"
