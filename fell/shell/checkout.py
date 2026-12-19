"""The two git reads behind the Home checkout line: the short commit of `HEAD`, and how many commits
`origin/main` is ahead of it, as last fetched (no fetch is made).

`checkout_state(folder)` returns `(commit, behind)`: `commit` the printed short hash without its
trailing newline, `behind` a whole number; either is `None` when its command failed or printed
something else. What the line says about them is `fell.core.screens.checkout_line`. Each command
runs through `fell.shell.sample.run_command`, the only place that starts a process, with the
environment `git_environment` makes (the caller's `GIT_` variables dropped, git's own config off).
"""

import os

from fell.core.environment import git_environment
from fell.shell.sample import run_command


def _printed(code, text):
    """The text a command printed, without surrounding white space, or None when it failed."""
    if code != 0 or text is None:
        return None
    return text.strip()


def checkout_state(folder):
    """(commit, behind) of the Home checkout in `folder`, each None when it could not be read."""
    env = git_environment(os.environ, os.devnull)
    commit = _printed(*run_command(("git", "-C", folder, "rev-parse", "--short", "HEAD"), env=env))
    count = _printed(*run_command(("git", "-C", folder, "rev-list", "--count", "HEAD..origin/main"), env=env))
    behind = int(count) if count is not None and count.isascii() and count.isdigit() else None
    return (commit or None, behind)
