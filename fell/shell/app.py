"""Fell's first two screens, Now and Work, served read-only to the machine they run on.

    python3 -m fell.shell.app serve        serve /now and /work on 127.0.0.1 until stopped
    python3 -m fell.shell.app page now     print the Now page once to standard output
    python3 -m fell.shell.app page work    print the Work page once to standard output

Settings (the environment): `FELL_SOURCE` is `sample` or `home` (`fell.core.source`);
`FELL_HOME_CHECKOUT` is the folder of a Home checkout, required for `home` and ignored for `sample`;
`FELL_PORT` is a whole number from 1024 to 65535, 8420 when unset.

The shell here only gathers facts and acts: the decisions are `fell.core.screens` (what each screen
shows), `fell.core.picture` (what is kept and how fresh it is) and `fell.core.access` (who may
read the page, what may become a link). The templates in `templates/` only lay out what the core
gave; their automatic escaping is what keeps a string from the data from becoming markup, and no
template marks a string safe. A poller (home only) fires `poll_once` every `POLL_SECONDS`: it
reads the two Home commands and the checkout, and keeps the result under a lock. A request reads
what is kept and the clock, builds the views and renders: it starts no command. The sample is read
once at start, and its own `now` is the clock, so a sample page is the same on every run.

The server binds 127.0.0.1 only and answers 403, with no body, to any request whose `Host` header
is not the machine's own address on the app's port. Exit codes:

- 0: ok
- 1: FELL_SOURCE is unset or not allowed; `home` without FELL_HOME_CHECKOUT; FELL_PORT is bad; the
  port cannot be listened on (one line on standard error)
- 2: the sample cannot be read (one line on standard error)
- 3: usage
"""

import base64
import os
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, abort, redirect, render_template, request
from werkzeug.serving import make_server

from fell.core.access import host_allowed, safe_url
from fell.core.picture import POLL_SECONDS, current_picture, remember
from fell.core.screens import checkout_line, now_view, time_text, work_view
from fell.core.shapes import KIND_BOTH, KIND_PLAN, SAMPLE_KINDS, parse_time
from fell.core.source import HOME_READS, SOURCE_HOME, sample_folder, source_of
from fell.shell.checkout import checkout_state
from fell.shell.sample import SourceRefused, Unreadable, read_all, read_json, run_command

DESIGN = Path(__file__).resolve().parents[2] / "design"
HOST = "127.0.0.1"
DEFAULT_PORT = 8420
EXIT_OK, EXIT_SETTING, EXIT_UNREADABLE, EXIT_USAGE = 0, 1, 2, 3
USAGE = "usage: python3 -m fell.shell.app (serve | page now | page work)"


def port_of(env):
    """(port, None) for FELL_PORT, 8420 when it is unset; else (None, one line). A good port is a
    whole number written in ASCII digits from 1024 to 65535."""
    text = env.get("FELL_PORT")
    if text is None:
        return (DEFAULT_PORT, None)
    if text.isascii() and text.isdigit() and 1024 <= int(text) <= 65535:
        return (int(text), None)
    return (None, f"FELL_PORT is {text!r}; set it to a whole number from 1024 to 65535")


class Kept:
    """What the poller keeps, read under a lock: the reads that `remember` carries and the checkout
    state `(commit, behind)`."""

    def __init__(self, reads=(), checkout=(None, None)):
        self._lock = threading.Lock()
        self._reads = list(reads)
        self._checkout = checkout

    def snapshot(self):
        with self._lock:
            return list(self._reads), self._checkout

    def update(self, reads, checkout):
        with self._lock:
            self._reads, self._checkout = list(reads), checkout


def run_home_in(checkout):
    """The `run_home` of the home source: runs the command's first word as `<checkout>/scripts/<word>`
    with the rest of its argv, in the checkout, with the caller's own environment (the Home scripts
    need it for `gh`). Only the commands of HOME_READS run; any other argv gives `(1, None)`."""
    allowed = {argv for _, argv in HOME_READS}

    def run_home(argv):
        if tuple(argv) not in allowed:
            return (1, None)
        return run_command([os.path.join(checkout, "scripts", argv[0]), *argv[1:]], cwd=checkout)

    return run_home


def poll_once(env, run_home, read_checkout, kept, now):
    """One poll: read every Home command, stamped with `now`, and keep what `remember` carries.
    A refused setting or an unreadable source is a failed poll: nothing is kept and the next poll
    runs."""
    try:
        fresh = read_all(env, run_home, time_text(now))
    except (SourceRefused, Unreadable):
        return
    reads, _ = kept.snapshot()
    kept.update(remember(reads, fresh, now), read_checkout())


def poll_loop(poll, wait):
    """Call `poll`, then `wait()`, until `wait()` is true: the first poll is at once."""
    while True:
        poll()
        if wait():
            return


def start_poller(poll, stop):
    """Start the daemon thread that polls every POLL_SECONDS until `stop` (an Event) is set."""
    thread = threading.Thread(target=poll_loop, args=(poll, lambda: stop.wait(POLL_SECONDS)), daemon=True)
    thread.start()
    return thread


def whole_seconds():
    return int(time.time())


def screens(kept, now):
    """The two views and the checkout line, from what is kept and `now`."""
    reads, (commit, behind) = kept.snapshot()
    picture = current_picture(reads, now, SAMPLE_KINDS)
    now_screen = now_view(picture[KIND_BOTH], now)
    work_screen = work_view(picture[KIND_BOTH], picture[KIND_PLAN], now)
    return now_screen, work_screen, checkout_line(commit, behind)


def render_screen(name, kept, now):
    """The HTML of the screen `name` (`now` or `work`); needs an application context."""
    now_screen, work_screen, line = screens(kept, now)
    view = now_screen if name == "now" else work_screen
    return render_template(f"{name}.html", page=name, view=view, nav_count=now_screen["count"], checkout=line)


def create_app(port, kept, clock, design=DESIGN):
    """The Flask app for `port`: `kept` is a Kept, `clock()` the present time in whole seconds."""
    app = Flask(__name__, static_folder=None)
    app.jinja_env.filters["safe_link"] = safe_url
    stylesheet = (design / "fell.css").read_bytes()
    font = base64.b64decode((design / "fonts" / "manrope.woff2.b64").read_bytes())

    @app.before_request
    def only_this_machine():
        # The header as sent: `request.host` falls back to the bind address when it is missing.
        if not host_allowed(request.headers.get("Host"), port):
            return Response("", status=403)
        return None

    @app.get("/")
    def root():
        return redirect("/now")

    @app.get("/now")
    def now_page():
        return render_screen("now", kept, clock())

    @app.get("/work")
    def work_page():
        return render_screen("work", kept, clock())

    @app.get("/assets/fell.css")
    def css():
        return Response(stylesheet, mimetype="text/css")

    @app.get("/assets/manrope.woff2")
    def manrope():
        # The type is named here: the machine's own table of types is not trusted.
        return Response(font, content_type="font/woff2")

    @app.errorhandler(404)
    def not_found(_error):
        return Response("Not found", status=404, mimetype="text/plain")

    return app


def run_server(app, host, port):
    """Serve `app` on `host:port` until stopped, on the plain Werkzeug server: it starts nothing that
    restarts the process or lets a visitor run code, whatever the environment says."""
    make_server(host, port, app, threaded=True).serve_forever()


def _say(stream, line):
    stream.write(line + "\n")


def _read_sample(env):
    """(reads, now) of the sample folder: the manifest's reads and its own `now` as seconds."""
    reads = read_all(env, run_command, "")
    manifest = read_json(os.path.join(sample_folder(env), "reads.json"), "reads.json")
    return reads, parse_time(manifest["now"])


def main(argv, env, out, err, run=run_server):
    """Run one command line; returns the exit code (see the module docstring). `run(app, host, port)`
    serves the app."""
    if argv not in (["serve"], ["page", "now"], ["page", "work"]):
        _say(err, USAGE)
        return EXIT_USAGE
    source, problem = source_of(env)
    if problem is not None:
        _say(err, f"fell: source refused: {problem}")
        return EXIT_SETTING
    port, problem = port_of(env)
    if problem is not None:
        _say(err, f"fell: {problem}")
        return EXIT_SETTING
    checkout = env.get("FELL_HOME_CHECKOUT")
    if source == SOURCE_HOME and not checkout:
        _say(err, "fell: FELL_SOURCE is 'home' but FELL_HOME_CHECKOUT is not set; set it to the folder of a Home checkout")
        return EXIT_SETTING
    kept = Kept()
    poll = None
    if source == SOURCE_HOME:
        run_home = run_home_in(checkout)

        def poll():
            poll_once(env, run_home, lambda: checkout_state(checkout), kept, whole_seconds())

        clock = whole_seconds
    else:
        try:
            reads, sample_now = _read_sample(env)
        except Unreadable as error:
            _say(err, f"fell: sample could not be read: {error}")
            return EXIT_UNREADABLE
        kept.update(reads, (None, None))

        def clock():
            return sample_now

    app = create_app(port, kept, clock)
    if argv[0] == "page":
        if poll is not None:
            poll()
        with app.app_context():
            page = render_screen(argv[1], kept, clock())
        out.write(page)
        return EXIT_OK
    stop = threading.Event()
    if poll is not None:
        start_poller(poll, stop)
    try:
        run(app, HOST, port)
    except OSError as error:
        _say(err, f"fell: cannot serve on {HOST}:{port} ({error.strerror})")
        return EXIT_SETTING
    finally:
        stop.set()
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ, sys.stdout, sys.stderr))
