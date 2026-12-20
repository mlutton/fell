#!/usr/bin/env python3
"""Run the whole suite in one process: `tests/by_value/` first, then `tests/with_effects/`.

A by-value test decides things from values. It may read and write files, use `tempfile` and
`importlib`, and call the app through Flask's in-process test client. It may not start a process,
open a socket, start a thread, sleep or signal: those tests go in `tests/with_effects/`. The guard is
one audit hook (`sys.addaudithook`), installed before the first by-value file loads. While the phase
is "by value" it refuses each event of `REFUSED` by raising from the hook, so the effect does not
happen, and it also records the event, so the run fails even when the test swallows the exception.
The refusal is one line on standard error, once for each distinct file, test and event:
`<path>: <test id>: <event>: a test with this effect goes in tests/with_effects/`. An effect while
no test is running (at import, in `setUpModule`, `setUpClass`, a cleanup) names `(outside a test)`.

`REFUSED` is the effect rows of Python's audit events table
(https://docs.python.org/3/library/audit_events.html), confirmed against it on 2026-12-20 (the page
then described Python 3.15; each name was also fired on 3.14 where a test can fire it). The guard is a
hook over open input: what it names it refuses; what Python raises no event for it does not see.
Known gaps, each pinned by a test that shows it passes:

- a `faulthandler.dump_traceback_later` timer, a blocking `os.pipe` read, an import alone that
  starts nothing (`werkzeug.serving`), a file written outside a temporary folder: no event;
- waits with a timeout (`threading.Event().wait(0.01)`, `select.select`, `Lock.acquire(timeout=...)`):
  no event, so a by-value test that waits costs wall time unseen; the stage's `timeout` is the only
  bound;
- `signal.alarm`, `signal.setitimer` and `signal.raise_signal` (a signal to the test's own process):
  no event; the hook refuses only a signal sent to another process or thread (`os.kill`,
  `os.killpg`, `signal.pthread_kill`);
- `import tests.with_effects.<file>` by a by-value file resolves as a namespace package from the
  repository root (the runner keeps the effects folder off the path for plain names only);
- a process started at interpreter exit (`atexit.register`) or by a finalizer (`__del__`) runs after the
  test, outside the by-value phase: no refusal, and it holds a merge all the same;
- an effect in a class's `tearDownClass` or a module's `tearDownModule` runs when the next class or
  module starts, so the line names the file then running;
- on Python 3.12 a sleep raises no event, and a `multiprocessing` `spawn` raises none on 3.12 and
  3.13 (on 3.14 only `_posixsubprocess.fork_exec`).

What holds a merge: a by-value test that starts a process, socket or thread, sleeps or signals
another process or thread; a
refused event that does not fail the run; a moved file that by-value tests still import.

The run prints one `Ran N tests in X s` and `OK` or `FAILED`, and exits 0 or 1, as unittest does, so
`checks/all.sh` reads it the same way. Two files of one name in the two folders, a folder with no
tests, a path under `tests/` that is not loaded (a sub-package, a linked folder, a third folder, an
`__init__.py` or a `test*.py` name that is not `test_*.py`, each of which `unittest discover` could
have run; `layout_problems` is the table) and a file that fails to import (never a skip) fail the run.

Exit codes: 0 every test passed and nothing was refused; 1 a test failed, an effect was refused, or
the layout is wrong.

Functional core: `refused_effect(event, phase)`. Shell: the hook, the phase, `sys.path`, loading and
running.
"""

import sys
import time
import unittest
import warnings
from importlib import util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("tests/by_value", "tests/with_effects")

BY_VALUE = "by value"
WITH_EFFECTS = "with effects"
OUTSIDE_A_TEST = "(outside a test)"

REFUSED = frozenset({
    # process
    "subprocess.Popen", "_posixsubprocess.fork_exec", "os.system", "os.exec", "os.posix_spawn",
    "os.spawn", "os.fork", "os.forkpty", "os.kill", "os.killpg", "signal.pthread_kill",
    "ctypes.dlopen", "ctypes.call_function", "sys.remote_exec",
    # socket
    "socket.__new__", "socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname",
    "socket.gethostbyaddr", "socket.getnameinfo", "socket.getservbyname", "socket.getservbyport",
    # thread
    "_thread.start_new_thread", "_thread.start_joinable_thread",
    # time and the outside world
    "time.sleep", "webbrowser.open",
})


def refused_effect(event, phase):
    """The refusal text for an audit event, or None. Decided from the event's name and the phase alone."""
    if phase != BY_VALUE:
        return None
    if not isinstance(event, str):
        return f"{event!r}: an event whose name is not text is refused; a test with this effect goes in tests/with_effects/"
    if event in REFUSED:
        return f"{event}: a test with this effect goes in tests/with_effects/"
    return None


class Guard:
    """The hook's state: the phase, the file and test now running, and every refusal made."""

    def __init__(self):
        self.phase = None
        self.path = None
        self.test = None
        self.lines = []
        self._seen = set()

    def __call__(self, event, args):
        reason = refused_effect(event, self.phase)
        if reason is None:
            return
        test = self.test or OUTSIDE_A_TEST
        key = (self.path, test, event if isinstance(event, str) else repr(event))
        line = f"{self.path}: {test}: {reason}"
        if key not in self._seen:
            self._seen.add(key)
            self.lines.append(line)
        raise RuntimeError(line)


class Result(unittest.TextTestResult):
    guard = None

    def startTest(self, test):
        self.guard.test = test.id()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.guard.test = None


class ImportFailure(unittest.TestCase):
    def __init__(self, path, error):
        super().__init__("runTest")
        self.path, self.error = path, error

    def id(self):
        return f"import of {self.path}"

    def runTest(self):
        raise self.error


class FileSuite(unittest.TestSuite):
    """One file's tests. Before it runs it tells the guard its phase and its path; a file of the
    effects folder is loaded, with all the others of that folder, by `load_first` at that moment."""

    def __init__(self, guard, name, phase, load_first=None):
        super().__init__()
        self.guard, self.name, self.phase, self.load_first = guard, name, phase, load_first

    def run(self, result, debug=False):
        self.guard.phase = self.phase
        if self.load_first:
            self.load_first()
        self.guard.path = self.name
        return super().run(result, debug)


def test_files(folder):
    return sorted((ROOT / folder).glob("test_*.py"))


def load(path):
    """The tests of one file, loaded by its plain name with its folder on sys.path (and the pattern
    `unittest discover` passes to a module's `load_tests`); a failed import is a failing test."""
    folder = str(path.parent)
    if folder not in sys.path:
        sys.path.insert(0, folder)
    name = path.stem
    try:
        spec = util.spec_from_file_location(name, path)
        module = util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return unittest.defaultTestLoader.loadTestsFromModule(module, pattern="test*.py")
    except BaseException as error:
        return unittest.TestSuite([ImportFailure(path.relative_to(ROOT).as_posix(), error)])


def layout_problems(entries):
    """The problems in the layout of `tests/`, decided from its entries alone.

    `entries` is every path under `tests/` as `(path relative to the repository root, kind)`, where
    kind is "file", "dir" or "link" (a link of any target, never followed). A run loads only
    `tests/by_value/test_*.py` and `tests/with_effects/test_*.py`; anything else `unittest discover`
    could have run, or that could hide a test from the hook, is a problem and names its path:
    a folder or link anywhere under `tests/` other than the two folders, an `__init__.py`, and a
    `test*.py` name that is not `test_*.py` directly in one of the two folders, and anything but a
    `.pyc` file inside a `__pycache__` folder (`discover` imports a package there). What is inside a
    problem folder is not reported again.
    """
    folders = {"tests/by_value", "tests/with_effects"}
    problems = []
    for path, kind in sorted(entries):
        parts = path.split("/")
        name = parts[-1]
        if len(parts) > 3 and "__pycache__" not in parts[:3]:
            continue  # inside a problem folder, which is reported by its own path
        if "__pycache__" in parts[:-1]:
            bad = not (kind == "file" and name.endswith(".pyc") and parts[-2] == "__pycache__")
        elif name == "__pycache__":
            bad = kind != "dir"
        elif kind in ("dir", "link"):
            bad = not (len(parts) == 2 and path in folders and kind == "dir")
        elif name == "__init__.py":
            bad = True
        elif name.startswith("test") and name.endswith(".py"):
            bad = not (len(parts) == 3 and "/".join(parts[:2]) in folders and name.startswith("test_"))
        else:
            bad = False
        if bad:
            problems.append(f"{path} is not loaded: only tests/by_value/test_*.py and tests/with_effects/test_*.py are, and no other folder, link, `__init__.py` or `test*.py` name is allowed under tests/, and only `.pyc` files inside `__pycache__`")
    seen = {}
    for path, kind in sorted(entries):
        parts = path.split("/")
        if kind == "file" and len(parts) == 3 and parts[1] in ("by_value", "with_effects") and parts[2].endswith(".py"):
            seen.setdefault(parts[2], []).append(path)
    for name, paths in sorted(seen.items()):
        if len(paths) > 1:
            problems.append(f"{paths[-1]} is in both folders: a module name is imported once, so give each file its own name")
    return problems


def tests_entries():
    """Every path under `tests/` with its kind; a link is reported, never followed."""
    entries, stack = [], [ROOT / "tests"]
    while stack:
        for entry in sorted(stack.pop().iterdir()):
            path = entry.relative_to(ROOT).as_posix()
            if entry.is_symlink():
                entries.append((path, "link"))
            elif entry.is_dir():
                entries.append((path, "dir"))
                stack.append(entry)
            else:
                entries.append((path, "file"))
    return entries


def layout_errors():
    errors = layout_problems(tests_entries())
    for folder in FOLDERS:
        if not test_files(folder):
            errors.append(f"{folder} has no tests")
    return errors


def main():
    sys.path[:] = [str(ROOT)] + [p for p in sys.path if Path(p or ".").resolve() != Path(__file__).resolve().parent]
    errors = layout_errors()
    guard = Guard()
    sys.addaudithook(guard)
    stream = sys.stderr
    result = unittest.TextTestRunner(stream=stream, resultclass=Result)._makeResult()
    result.guard = guard
    started = time.perf_counter()
    unittest.registerResult(result)
    result.startTestRun()
    by_value = [(path, FileSuite(guard, path.relative_to(ROOT).as_posix(), BY_VALUE)) for path in test_files(FOLDERS[0])]
    effects = [(path, FileSuite(guard, path.relative_to(ROOT).as_posix(), WITH_EFFECTS)) for path in test_files(FOLDERS[1])]

    def default_warnings():
        if not sys.warnoptions:
            warnings.simplefilter("default")  # set after the imports, as `python -m unittest` does

    def load_effects():
        """Load every effects file at the start of the effects phase, so the effects folder is on no path
        and its imports run in no by-value phase while by-value tests run."""
        for path, suite in effects:
            suite.load_first = None
            guard.path, guard.test = suite.name, None
            suite.addTest(load(path))
        default_warnings()

    if effects:
        effects[0][1].load_first = load_effects
    guard.phase = BY_VALUE
    for path, suite in by_value:  # every by-value file is loaded first, as `discover` does
        guard.path, guard.test = suite.name, None
        suite.addTest(load(path))
    with warnings.catch_warnings():
        default_warnings()
        unittest.TestSuite([suite for _, suite in by_value + effects])(result)
    guard.test = None
    guard.phase = None
    result.stopTestRun()
    elapsed = time.perf_counter() - started
    result.printErrors()
    for line in errors + guard.lines:
        print(line, file=stream)
    count = result.testsRun
    print(f"\nRan {count} test{'' if count == 1 else 's'} in {elapsed:.3f}s\n", file=stream)
    failed = not result.wasSuccessful() or bool(errors) or bool(guard.lines)
    print("FAILED" if failed else "OK", file=stream)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
