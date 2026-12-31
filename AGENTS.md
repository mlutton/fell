# Working on Fell

This is a public repository: nothing in any file, commit message or pull request may hold contact details, credentials, personal data, home-folder or other private paths, host names, network addresses, a person's name, a link to a session, or a private ticket number.

Fell's own rule: no real ticket title, session name, private-tracker ticket number or host path appears anywhere in the repository: not in a file, a fixture, a screenshot, a commit message or a pull request. Only the sample data does, which this repository calls "the sample project".

## Everyone

- For a change that adds or replaces a file under `docs/screenshots/`, the builder and the reviewer each open every image before it is pushed and see that it shows only the sample project, because no scan reads a picture.
- Work in your own git worktree beside the clone, made from `origin/main`. Leave the main clone and other worktrees as they are.
- The rules are in `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`. The core is `fell/core`; effects go in `fell/shell`.
- The check command is `./checks/all.sh`. It takes no arguments. Exit 0: it passed, and a commit may follow. Exit 1: a stage failed; fix the code and run it again. Exit 2: it could not run (a listed Python is missing, for example); stop and report.
- The check needs Git and Ruff 0.14.10, found through `RUFF` or `PATH`. The shared files `checks/check_lint.py` and `ruff-shared.toml` are changed in Reed and copied here.
- A test run by hand, outside `./checks/all.sh`, starts under `ulimit -f 200000; ulimit -v 4000000`.
- New tests go in `tests/by_value/` as `test_*.py` when they start no process, socket or thread, and in `tests/with_effects/` when they do, or the check never runs them. A test folder holds no sub-folder and no link; only `test_*.py` there are run. The check refuses a by-value test that starts a process, opens a socket, starts a thread, sleeps or signals another process or thread (`checks/run_tests.py`). Flask is the runtime dependency, pinned with hashes in `checks/requirements.txt`; another runtime dependency needs a ticket.
- These change only when the ticket says so: `tests/by_value/core_check_data.json`, every test file already in `tests/by_value/` or `tests/with_effects/` when the ticket starts, `checks/`, `.githooks/`, `.github/`, the standards files and this file. A guard is never loosened to get a green check.
- The commit hooks are switched on once per clone by its owner (`README.md`, "Commit hooks"). Before your first commit run `git config core.hooksPath`; when it does not print `.githooks`, stop and report. A refused commit means fix the text.
- Merging and repository settings are the owner's.

## When you build

- Run `code-review` before handoff, with the merge base as the fixed point and the ticket as the spec.
- A pull request body follows `.github/pull_request_template.md`, including "Red first" and "Merge danger".

## Read when

- reviewing: `CODING_STANDARDS_SHARED.md`, then `CODING_STANDARDS.md`
- what the checks do: `README.md`
