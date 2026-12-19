# fell

Early. Nothing is stable.

## Layout

- `fell/core`: decisions, as pure modules. The shared check `tests/by_value/test_the_core_has_no_effects.py` reads their source and fails on an effect. Its data is `tests/by_value/core_check_data.json`. Time is passed in as a value.
- `fell/shell`: everything that reads a file, a clock or the network.
- `design`: mock-ups of the screens, as plain pages on one stylesheet, with sample data only. Start at `design/README.md`.

## Checking a change

Python 3.12 or later, standard library only. The supported versions, 3.12, 3.13 and 3.14, are listed in `checks/python-versions`.

```
./checks/all.sh
```

The stages, in order: `imports` (every module imports, and every import written inside a function resolves), `core` (the shared core check), `tests` (the whole suite, `python3 -m unittest discover -s tests/by_value`), then `tests on X.Y` for each other listed version. Every listed version must be installed: `pythonX.Y` on `PATH`, or one that `uv python find` finds (`uv python install X.Y`). Exit 0 means it passed, 1 that a stage failed, 2 that it could not run, 3 that an argument was given. The hosted job (`.github/workflows/check.yml`) runs the same file for every pull request, one job per listed version.

Each stage runs under a file-size limit of 200,000 blocks, an address-space limit of 4,000,000 KB and a 300-second timeout, so a runaway test is stopped instead of using up the machine's memory.

The tests alone: `python3 -m unittest discover -s tests/by_value`.

## Commit hooks

Once per clone: `git config core.hooksPath .githooks`, and `git config fell.privateScan <the private-text scan program>`. The hooks refuse a commit whose author or committer is not the clone's GitHub no-reply address, and a commit whose message or staged files fail the scan. `git commit --no-verify` and commits made by rebase or cherry-pick are not covered.
