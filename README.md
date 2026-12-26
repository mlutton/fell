# fell

Early. Nothing is stable.

## Layout

- `fell/core`: decisions, as pure modules. The shared check `tests/by_value/test_the_core_has_no_effects.py` reads their source and fails on an effect. Its data is `tests/by_value/core_check_data.json`. Time is passed in as a value.
- `fell/shell`: everything that reads a file, a clock or the network.
- `design`: mock-ups of the screens, as plain pages on one stylesheet, with sample data only. Start at `design/README.md`.
- `sample`: the made-up data that `FELL_SOURCE=sample` reads, described in `sample/README.md`. Check it with `python3 -m fell.shell.sample check`, run from the repository root.

## Checking a change

Python 3.14 or later. Flask is the one dependency, pinned with hashes in `checks/requirements.txt`. The supported version, 3.14, is listed in `checks/python-versions`.

```
./checks/all.sh
```

The stages, in order: `imports` (every module imports, and every import written inside a function resolves), `core` (the shared core check), `tests` (the whole suite, `python3 checks/run_tests.py`: first `tests/by_value/`, whose tests may start no process, socket or thread, then `tests/with_effects/`), then `tests on X.Y` for each other listed version (none while the file lists only 3.14). The first pass runs on the interpreter `$PYTHON` names, resolved once with `command -v`. After a tests stage the check prints one `time: <path> <seconds> s` line for each test file (CPU seconds, children included); a file over 3.0 seconds in `tests/by_value/` or 30.0 seconds in `tests/with_effects/` fails the stage with a `slow:` line. Every listed version must be installed: `pythonX.Y` on `PATH`, or one that `uv python find` finds (`uv python install X.Y`). The check needs `uv`: it makes one virtual environment for each listed version in a temporary folder, installs `checks/requirements.txt` into it with `uv pip install --require-hashes --compile-bytecode`, and removes it on exit, so a first run on a machine needs the network once and a later run on a machine with `uv`'s cache does not. The hosted job installs the same file with hashes first and sets `FELL_CHECK_ONE_PYTHON=1`, which makes no environment and needs no `uv` (the check then needs `import flask` to work for `$PYTHON`). Exit 0 means it passed, 1 that a stage failed, 2 that it could not run, 3 that an argument was given. The hosted job (`.github/workflows/check.yml`) runs the same file for every pull request, one job per listed version.

Each stage runs under a file-size limit of 200,000 blocks, an address-space limit of 4,000,000 KB and a 300-second timeout, so a runaway test is stopped instead of using up the machine's memory.

The tests alone: `python3 checks/run_tests.py`, in a virtual environment made as the check makes it (`uv venv`, then `uv pip install --require-hashes --compile-bytecode -r checks/requirements.txt` into it), because the tests import Flask.

## Running the pages

Now, Work, Ticket and the Answer log are available on this machine, and on listed devices under [remote access](#remote-access). In a virtual environment that holds the requirements (see above), start Fell with:

```
FELL_SOURCE=sample python3 -m fell.shell.app serve
```

then open `http://localhost:8420/now`. `FELL_SOURCE` is `sample` (the folder `sample/`, with its own clock) or `home` (which also needs `FELL_HOME_CHECKOUT`, the folder of a Home checkout, whose `scripts/work-status` and `scripts/plan-view` are run every 3 minutes). `FELL_PORT` is 8420 unless set, from 1024 to 65535. The server listens on `127.0.0.1` only. It answers a request that carries no forwarding header (`X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto` or `Tailscale-Funnel-Request`) when its `Host` header is that address on that port, and a forwarded request only under [remote access](#remote-access). Any other request gets 403, and no page may be framed. `python3 -m fell.shell.app page now` (or `page work`) prints one page and exits.

Open a ticket from Now or Work, or go to `/ticket/<number>` for its question, state, newest comment and scope. `python3 -m fell.shell.app page ticket <number>` prints the same page. The sample reads the ticket file on request. With `FELL_SOURCE=home`, Fell runs `scripts/ticket-view <number>` in `FELL_HOME_CHECKOUT` for a Ticket `GET` or `HEAD`, the page printed at the command line, and the Ticket page shown after an answer POST. A request with `Sec-Fetch-Site` must send exactly one value of `same-origin` or `none` to read the ticket. If Fell refuses the read, follow the link on the Ticket page to read it.

Posting a Ticket answer is the only write. In Home mode it runs the checkout’s answer command under `scripts/` and posts under your name. Sample mode shows what it would run. If Fell cannot confirm a post, check the ticket on GitHub before trying again.

Stop Fell with Ctrl-C (SIGINT), SIGTERM, or by closing the terminal (SIGHUP); a signal that was ignored when Fell started stays ignored. A running ticket read is killed at once. A running answer is waited for, up to its limit of 300 seconds, and Fell says on standard error how it ended; meanwhile it accepts no new connection. A second Ctrl-C or SIGTERM kills the answer command, which may already have posted: check the ticket on GitHub. A second SIGHUP changes nothing.

Now links to `/answers` and shows how many lines are new since you last opened the Answer log. The count compares the current number of lines with the last total saved in that browser. The page lists the lines newest first in reverse file order. Each valid line shows its time, links to the ticket and comment, and says how the answer was posted. A malformed line shows its text. `python3 -m fell.shell.app page answers` prints the page with all lines counted as new.

In Home mode Fell reads `answers.log` from `FELL_STATE_DIR` when set. The fallbacks are `fell` under `XDG_STATE_HOME` and then `.local/state/fell` under `HOME`. Empty or relative settings are treated as unset. In sample mode the log comes from `FELL_SAMPLE_DIR`, which defaults to `sample`.

## Remote access

Fell can also be opened from other devices over Tailscale, through `tailscale serve` on the machine that runs it. It has no login and posts answers under your name, so it takes requests only from the devices you list.

Two settings turn it on. Set both or neither; with one alone, or a bad value, Fell does not start.

- `FELL_REMOTE_HOST`: the one DNS name the devices use, with no scheme, port or final dot.
- `FELL_REMOTE_DEVICES`: the device addresses, comma-separated with no spaces, in lower case. List both the IPv4 and the IPv6 address of each device (`tailscale ip <device>`).

A forwarded request is answered only when its `Host` is that name, `X-Forwarded-Proto` is `https`, `X-Forwarded-For` is exactly one listed address and it carries no `Tailscale-Funnel-Request` header.

```
FELL_SOURCE=sample FELL_PORT=8430 FELL_REMOTE_HOST=fell.example \
  FELL_REMOTE_DEVICES=192.0.2.7,2001:db8::7 python3 -m fell.shell.app serve
tailscale serve --bg 8430
```

The values above are examples; `tailscale serve --bg <port>` serves HTTPS on port 443.

- Stop any older Fell on the port, and open the new one on this machine before you run `serve`.
- `serve --bg` stays on and forwards to whatever holds the port. Give the served Fell its own `FELL_PORT`, not the default 8420 that any other checkout of Fell uses. It must equal the port given to `serve`, which nothing checks.
- Turn remote access off with `tailscale serve reset`.
- Never use `tailscale funnel`, which is public, or a serve mode other than the HTTPS web proxy (not `--tcp`, `--tls-terminated-tcp` or `--tun`). Those pass bytes through with no headers, so Fell cannot tell a remote device from a local one.
- A program on this machine can forge the headers, and a listed device that runs agents lets them post.

## Commit hooks

Once per clone: `git config core.hooksPath .githooks`, and `git config fell.privateScan <the private-text scan program>`. The hooks refuse a commit whose author or committer is not the clone's GitHub no-reply address, and a commit whose message or staged files fail the scan. `git commit --no-verify` and commits made by rebase or cherry-pick are not covered.
