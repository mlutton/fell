# fell

Early. Nothing is stable.

Fell is a small web app you run on your own machine. It shows what is waiting on you and what work is in progress, and it posts your answers to GitHub tickets.

![The Now page: four things that need you, longest wait first](docs/screenshots/now.png)
*Now, showing sample data: part of the sample is `not read` on purpose.*

![The Ticket page: a question for the owner, the ticket's state, newest comment and scope, and a box for the answer](docs/screenshots/ticket.png)
*A ticket, showing sample data: its `failed read`, its "Home checkout not read" line and its "sample-org/sample-extras was not read" line are part of the sample.*

How to take them again: [`docs/retaking-screenshots.md`](docs/retaking-screenshots.md).

## Layout

- `fell/core`: decisions, as pure modules. The shared check `tests/by_value/test_the_core_has_no_effects.py` reads their source and fails on an effect. Its data is `tests/by_value/core_check_data.json`. Time is passed in as a value.
- `fell/shell`: everything that reads a file, a clock or the network.
- `design`: mock-ups of the screens, as plain pages on one stylesheet, with sample data only. Start at `design/README.md`.
- `sample`: the made-up data that `FELL_SOURCE=sample` reads, described in `sample/README.md`. Check it with `python3 -m fell.shell.sample check`, run from the repository root.

## Checking a change

Python 3.14 or later. Flask is the runtime dependency, pinned with hashes in `checks/requirements.txt`. The check needs Git and Ruff 0.14.10, found through `RUFF` or `PATH`. Install the pinned Ruff version with `python3 -m pip install -r requirements-dev.txt`. The shared files `checks/check_lint.py` and `ruff-shared.toml` are changed in Reed and copied here. The supported version, 3.14, is listed in `checks/python-versions`.

```
./checks/all.sh
```

The stages, in order: `lint` (Ruff, once per invocation), `imports` (every module imports, and every import written inside a function resolves), `core` (the shared core check), `tests` (the whole suite, `python3 checks/run_tests.py`: first `tests/by_value/`, whose tests may start no process, socket or thread, then `tests/with_effects/`), then `tests on X.Y` for each other listed version (none while the file lists only 3.14). The first pass runs on the interpreter `$PYTHON` names, resolved once with `command -v`. After a tests stage the check prints one `time: <path> <seconds> s` line for each test file (CPU seconds, children included); a file over 3.0 seconds in `tests/by_value/` or 30.0 seconds in `tests/with_effects/` fails the stage with a `slow:` line. Every listed version must be installed: `pythonX.Y` on `PATH`, or one that `uv python find` finds (`uv python install X.Y`). The check needs `uv`: it makes one virtual environment for each listed version in a temporary folder, installs `checks/requirements.txt` into it with `uv pip install --require-hashes --compile-bytecode`, and removes it on exit, so a first run on a machine needs the network once and a later run on a machine with `uv`'s cache does not. The hosted job installs the same file with hashes first and sets `FELL_CHECK_ONE_PYTHON=1`, which makes no environment and needs no `uv` (the check then needs `import flask` to work for `$PYTHON`). Exit 0 means it passed, 1 that a stage failed, 2 that it could not run, 3 that an argument was given. The hosted job (`.github/workflows/check.yml`) runs the same file for every pull request, one job per listed version.

Each stage runs under a file-size limit of 200,000 blocks, an address-space limit of 4,000,000 KB and a 300-second timeout, so a runaway test is stopped instead of using up the machine's memory.

The tests alone: `python3 checks/run_tests.py`, in a virtual environment made as the check makes it (`uv venv`, then `uv pip install --require-hashes --compile-bytecode -r checks/requirements.txt` into it), because the tests import Flask.

## Running the pages

Now, Work, Ticket and the Answer log are available on this machine, and under [remote access](#remote-access) on the devices your Tailscale access rule admits. In a virtual environment that holds the requirements (see above), start Fell with:

```
FELL_SOURCE=sample python3 -m fell.shell.app serve
```

then open `http://localhost:8420/now`. `FELL_SOURCE` is `sample` (the folder `sample/`, with its own clock) or `home` (which also needs `FELL_HOME_CHECKOUT`, the folder of a Home checkout, whose `scripts/work-status` and `scripts/plan-view` are run every 3 minutes). Home is a repository that is not public, so without access to it only `sample` works. `FELL_PORT` is 8420 unless set, from 1024 to 65535. The server listens on `127.0.0.1` only. It answers a request that carries no forwarding header (`X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto` or `Tailscale-Funnel-Request`) when its `Host` header is `127.0.0.1`, `localhost` or `[::1]` with that port, and a forwarded request only under [remote access](#remote-access). Any other request gets 403, and no page may be framed. `python3 -m fell.shell.app page now` (or `page work`) prints one page and exits.

Now counts the rows that wait on you. A row the work read marks `for_owner` false is not counted; Now lists it under "Listed, not waiting on you".

**Recheck now** on the Now page reads again without waiting for the 3 minutes. In Home mode it runs the regular work and plan reads, and in sample mode it loads the sample folder again. Recheck now writes nothing. The page then says when it checked and names the counted items that no longer wait on you since the page you pressed from. It names none after a failed, stale or partial read. A check can take a minute or more; a press no more than 10 seconds after an earlier press's read began uses that read.

The button is a `POST` to `/now/recheck`, admitted by the same `Host` checks as the Ticket routes. It starts a read only for one `Origin` equal to `http://` and the request's `Host`, with `Sec-Fetch-Site` absent or `same-origin`; any other value of either gets 403. In home mode it also needs the [post secret](#post-secret).

Open a ticket from Now or Work, or go to `/ticket/<number>` for its question, state, newest comment and scope. `python3 -m fell.shell.app page ticket <number>` prints the same page. The sample reads the ticket file on request. With `FELL_SOURCE=home`, Fell runs `scripts/ticket-view <number>` in `FELL_HOME_CHECKOUT` for a Ticket `GET` or `HEAD`, the page printed at the command line, and the Ticket page shown after an answer POST. A request with `Sec-Fetch-Site` must send exactly one value of `same-origin` or `none` to read the ticket. If Fell refuses the read, follow the link on the Ticket page to read it.

The Ticket page shows cost by part and in total as weighted tokens using assumed weights, with the reasons for anything left uncounted and any reported Codex token counts. Work shows a cost column and a list of other tickets from the cost read. Home's `scripts/work-status --json --view cost --cost-cache` runs on a separate poller every half hour, as set by `COST_POLL_SECONDS` in `fell/core/picture.py`. The Home command keeps its own digest cache. Once it has a usable cache, it opens only new or changed session files. A ticket's total can fall when session files are deleted or truncated. Fell adds no writes of its own for cost. In Home mode, `page ticket` and `page work` also run the cost command once.

Posting a Ticket answer in Home mode runs the checkout’s answer command under `scripts/` and posts under your name. Sample mode shows what it would run. If Fell cannot confirm a post, check the ticket on GitHub before trying again.

### Post secret

Posts in home mode require a secret. Reading and sample mode need none.

Create a regular file with an absolute path. Use `umask 077` before creating it and generate the
secret with `python3 -c 'import secrets; print(secrets.token_urlsafe(24))'`, writing the output into
the file. The generated value can end with a newline. Set `FELL_SECRET_FILE` to that path and start
Fell. If the setting is empty, unset or the file is missing, Fell starts with posts refused. An
invalid setting or file stops startup.

Open `/key` in each browser at each address you use for Fell and paste the secret into the form.
The form ignores any space, tab or line break around the pasted secret.
To change the secret, rewrite the file, restart Fell and give each browser the new secret.
In home mode the `page` command prints the page as seen by a browser without the secret.

Stop Fell with Ctrl-C (SIGINT), SIGTERM, or by closing the terminal (SIGHUP); a signal that was ignored when Fell started stays ignored. A running ticket read is killed at once. Stopping `serve` does not kill or wait for a running cost read, so it can outlive Fell and write Home's cache. A running answer is waited for, up to its limit of 300 seconds, and Fell says on standard error how it ended; meanwhile it accepts no new connection. A second Ctrl-C or SIGTERM kills the answer command, which may already have posted: check the ticket on GitHub. A second SIGHUP changes nothing.

Now links to `/answers` and shows how many lines are new since you last opened the Answer log. The count compares the current number of lines with the last total saved in that browser. The page lists the lines newest first in reverse file order. Each valid line shows its time, links to the ticket and comment, and says how the answer was posted. A malformed line shows its text. `python3 -m fell.shell.app page answers` prints the page with all lines counted as new.

In Home mode Fell reads `answers.log` from `FELL_STATE_DIR` when set. The fallbacks are `fell` under `XDG_STATE_HOME` and then `.local/state/fell` under `HOME`. Empty or relative settings are treated as unset. In sample mode the log comes from `FELL_SAMPLE_DIR`, which defaults to `sample`.

## Remote access

Fell can also be opened from other devices over Tailscale, through `tailscale serve` on the machine that runs it, over plain HTTP inside the tailnet. The Tailscale access rule decides which devices get in and read; a post also needs the [post secret](#post-secret).

One setting turns it on: `FELL_REMOTE_HOST`, the exact `Host` the browser sends. That is the DNS name with `:<serve port>`; for serve port 80 give the name alone. No scheme, no final dot. With a bad value Fell does not start. Fell also does not start while `FELL_REMOTE_DEVICES` is set: it keeps no device list.

A forwarded request is answered only when its `Host` is that value, it has one `X-Forwarded-For` address, and it carries no `X-Forwarded-Proto` or `Tailscale-Funnel-Request` header.

```
FELL_SOURCE=sample FELL_PORT=8430 FELL_REMOTE_HOST=fell.example:8430 \
  python3 -m fell.shell.app serve
tailscale serve --bg --http=8430 8430
```

The values above are examples; the form is `tailscale serve --bg --http=<serve port> <FELL_PORT>`.

- Open it by typing the whole address, `http://` included, such as `http://fell.example:8430/now`, and bookmark it. The browser may show "Not secure".
- Open it only with Tailscale connected: plain HTTP does not prove which machine answered.
- A browser sends no `Sec-Fetch-Site` over plain HTTP, so any web page open on an admitted device, or on the machine that runs Fell, can make Fell read a ticket through the remote address, though that page cannot see the result or post.
- Stop any older Fell on the port, and open the new one on this machine before you run `serve`.
- `serve --bg` stays on and forwards to whatever holds the port. Give the served Fell its own `FELL_PORT`, not the default 8420 that any other checkout of Fell uses. The last number given to `serve` must equal that `FELL_PORT`, which nothing checks.
- Turn remote access off with `tailscale serve reset`.
- Never use `tailscale funnel`, which is public, or a serve mode other than the web proxy (not `--tcp`, `--tls-terminated-tcp` or `--tun`). Those pass bytes through with no headers, so Fell cannot tell a remote device from a local one.

## Commit hooks

Once per clone: `git config core.hooksPath .githooks`, and `git config fell.privateScan <the private-text scan program>`. The hooks refuse a commit whose author or committer is not the clone's GitHub no-reply address, and a commit whose message or staged files fail the scan. One kind of file is not given to the scan: a `.png` directly in `docs/screenshots/`. The hook lets it through only when it holds pixel data and nothing else (an 8-bit RGB PNG with the chunks `IHDR`, `IDAT` and `IEND`, at most 4096 pixels a side), and refuses it otherwise. The hook checks the file's form only: no scan reads what a picture shows, so open each one before it is pushed. `git commit --no-verify` and commits made by rebase or cherry-pick are not covered.
