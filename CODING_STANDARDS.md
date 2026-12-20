# Coding standards (fell)

Read `CODING_STANDARDS_SHARED.md` first. This file adds fell's own rules; where the two disagree, the shared file wins.

## Design

- **Layout.** A decision goes in `fell/core/` and an effect in `fell/shell/`. Only `fell/__init__.py` sits at the package root. The core is held free of effects by the shared check `tests/by_value/test_the_core_has_no_effects.py`, with fell's data in `tests/by_value/core_check_data.json` (the repository root, the core folder, the core modules the walk must find, and what a core module may use). The core folder holds only Python modules, folders named as Python names and their caches: a link, an extension module or any other file there fails the check. A name is added to that data file only after asking the question the check's docstring poses.
- **Handed-in objects.** The shell hands the core values and plans, never an object that reaches the world (a `Path`, a callable that runs a command, a hook). The check cannot see this; the reviewer looks for a core function that calls a method on a handed-in object whose result depends on the world, or that hands such an object on.

## Tests

- **The caller's environment.** A test that starts a process passes it `env=`, built from the caller's environment only with `fell.core.environment.git_environment(os.environ, os.devnull)`, which drops the caller's `GIT_` variables. `tests/by_value/test_no_test_passes_the_callers_environment.py` fails on a file under `tests/by_value/` or `tests/with_effects/` that does otherwise.
- **Two test folders.** A test that decides from values goes in `tests/by_value/`; it may read and write files and use `tempfile`, `importlib` and in-process Flask test clients, but it may not start a process, open a socket, start a thread, sleep or signal another process or thread. A test that does goes in `tests/with_effects/`. `checks/run_tests.py` runs the by-value folder under an audit hook that refuses those events and fails the run, naming the file, the test and the event; the hook does not see what Python raises no event for (its docstring lists the gaps). What holds a merge: a by-value test that starts a process, socket or thread, sleeps or signals another process or thread; a refused event that does not fail the run; a moved file that by-value tests still import.
