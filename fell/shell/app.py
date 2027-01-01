"""Fell's Now, Work, Ticket and Answer log screens, served to the machine they run on and, when remote access
is set, to the devices the Tailscale access rule admits.

    python3 -m fell.shell.app serve        serve the pages on 127.0.0.1 until stopped
    python3 -m fell.shell.app page now     print the Now page once to standard output
    python3 -m fell.shell.app page work    print the Work page once to standard output
    python3 -m fell.shell.app page answers    print the Answer log page once to standard output
    python3 -m fell.shell.app page ticket <number>    print a Ticket page once to standard output

Settings (the environment): `FELL_SOURCE` is `sample` or `home` (`fell.core.source`);
`FELL_HOME_CHECKOUT` is the folder of a Home checkout, required for `home` and ignored for `sample`;
`FELL_PORT` is a whole number from 1024 to 65535, 8420 when unset; `FELL_REMOTE_HOST` (one DNS name, with
`:<port>` unless that is 80) lets a forwarded request for that host read and answer through a plain-HTTP
proxy on this machine, such as `tailscale serve --http`. It does not start while `FELL_REMOTE_DEVICES`
is set.

Posts require a secret in home mode. Set `FELL_SECRET_FILE` to an absolute path and give each browser
the secret at `/key`. Reading and sample mode need none.

The shell here only gathers facts and acts: the decisions are `fell.core.screens` (what each screen
shows), `fell.core.picture` (what is kept and how fresh it is) and `fell.core.access` (who may
read the page, what may become a link). The templates in `templates/` only lay out what the core
gave; their automatic escaping is what keeps a string from the data from becoming markup, and no
template marks a string safe. A poller (home only) fires `poll_once` every `POLL_SECONDS`: it
reads the two Home commands and the checkout, and keeps the result under a lock. Requests read
what is kept and render the views. A separate poller fires every `COST_POLL_SECONDS` and runs Home's
cost read, which keeps a digest cache of its own and has a limit of 600 seconds; `page work` and
`page ticket` run it once. In Home mode Fell runs `ticket-view` for a Ticket GET, an
answer POST that re-renders the Ticket page, or `page ticket <number>`. Each Ticket read has a limit of
60 seconds. A request with Sec-Fetch-Site must send exactly one value of `same-origin` or `none`
to read the ticket. `HEAD` starts the read as `GET` does, so "a Ticket GET" here means `GET` or `HEAD`.
Posting a Ticket answer runs the answer command in Home mode. The sample
feeds are read at start, and the sample's own `now` is the clock. Sample tickets and the
answer log are read on request.

`POST /now/recheck`, the Recheck now button, reads the feeds again and renders Now with what dropped
off. `fell.core.recheck` decides whether a request may start a read and whether one is needed. It
shares one `ReadGate` with the regular poller. It runs the regular commands and writes nothing.
It needs the page's own `Origin`.

SIGINT, SIGTERM and SIGHUP stop `serve` and `page`, unless the signal was ignored when Fell started.
A running ticket read is killed at once, with its process group, and no ticket read or answer command
starts after a stop begins (the pollers' and a recheck's commands are not covered: `serve` neither
kills nor waits for a running cost read, which can outlive Fell and write Home's cache). A running answer is
waited for, under its own limit, while no new connection is accepted;
standard error says that Fell is waiting and how each answer ended. A SIGINT or SIGTERM after the first
stop kills the answer's group; a SIGHUP after it changes nothing. SIGKILL and SIGQUIT are not handled.

The server binds 127.0.0.1 only. A request that carries no forwarding header is answered only when its
`Host` header is the machine's own address on the app's port. A forwarded one is answered only when
`fell.core.access.admitted` says so. Every other request gets 403 with no body, and every response forbids
framing. Exit codes:

- 0: ok, and `serve` stopped by a signal
- 1: FELL_SOURCE is unset or not allowed; `home` without FELL_HOME_CHECKOUT; FELL_PORT is bad;
  FELL_SECRET_FILE is relative, unreadable, irregular or has invalid content;
  FELL_REMOTE_HOST is bad or FELL_REMOTE_DEVICES is set; the port cannot be listened on (one line on standard error; `serve` with no secret held has
  said first that posts are refused)
- 2: the sample cannot be read (one line on standard error)
- 3: usage
- 4: `page` was stopped by a signal
"""

import base64
import os
import secrets
import signal
import stat
import sys
import threading
import time
from pathlib import Path

from flask import Flask, Response, abort, g, redirect, render_template, request
from werkzeug.serving import WSGIRequestHandler, make_server

from fell.core.access import (
    NO_SECRET, admitted, form_notice, from_page, key_notice, needs_secret, one_value, post_allowed, refusal_line,
    remote_of, safe_url, secret_file_path, secret_from_bytes, typed_secret,
)
from fell.core.answer import (
    answer_failure, answer_may_have_posted, answer_result, decide_and_spend, needs_new_browser, remember_token,
    repeated_fields,
)
from fell.core.answerlog import answer_log_view, log_folder
from fell.core.cost import ticket_cost, work_cost
from fell.core.picture import COST_POLL_SECONDS, POLL_SECONDS, current_picture, remember
from fell.core.recheck import needs_read, recheck_allowed, recheck_result, seen_rows
from fell.core.rows import comment_heading, other_repository, pull_state, row_parts, since_text, text_below_heading
from fell.core.screens import checkout_line, now_view, time_text, work_view
from fell.core.shapes import KIND_BOTH, KIND_COST, KIND_PLAN, SAMPLE_KINDS, parse_time
from fell.core.source import SOURCE_HOME, SOURCE_SAMPLE, home_read_kind, sample_folder, source_of
from fell.core.ticket import remember_ticket, ticket_joins, ticket_number, ticket_read_allowed, ticket_view
from fell.shell.answerlog import read_answer_log
from fell.shell.checkout import checkout_state
from fell.shell.sample import (
    ANSWER_RUN_SECONDS, COST_RUN_SECONDS, AnswerStarted, SourceRefused, Stops, Unreadable,
    read_all, read_cost, read_json, run_answer_in,
    run_command, run_ticket_in, sample_ticket_reader,
)

DESIGN = Path(__file__).resolve().parents[2] / "design"
HOST = "127.0.0.1"
DEFAULT_PORT = 8420
ANSWER_BODY_BYTES = 130000
KEY_PATH = "/key"
KEY_COOKIE = "fell_key"
KEY_BODY_BYTES = 1024
KEY_COOKIE_SECONDS = 31536000
SECRET_FILE_BYTES = 1025
RECHECK_PATH = "/now/recheck"
RECHECK_REFUSED = "Nothing was read: the request did not come from this page."
TICKET_RUN_SECONDS = 60
TOKEN_CAP = 200
TOKEN_RANDOM_BYTES = 24
BROWSER_COOKIE = "fell_browser"
ANSWERS_SEEN_COOKIE = "fell_answers_seen"
ANSWERS_SEEN_SECONDS = 31536000
RAW_HOST_HEADER = "fell.raw_host"
FORWARDING_HEADERS = ("X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto", "Tailscale-Funnel-Request")
FRAMING_POLICY = "frame-ancestors 'none'"
EXIT_OK, EXIT_SETTING, EXIT_UNREADABLE, EXIT_USAGE, EXIT_STOPPED = 0, 1, 2, 3, 4
STOP_SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
USAGE = "usage: python3 -m fell.shell.app (serve | page now | page work | page ticket <number> | page answers)"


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

    def merge(self, fresh, clock, *, checkout=None):
        """Keep both pollers' reads, taking the time of the merge under the lock."""
        with self._lock:
            self._reads = remember(self._reads, fresh, clock())
            if checkout is not None:
                self._checkout = checkout


class ReadGate:
    """One read at a time, shared by the poller and the button. `read` takes no argument and returns whether
    it kept a new read; `clock` gives seconds that never go back."""

    def __init__(self, read, clock):
        self._read, self._clock = read, clock
        self._lock = threading.Lock()
        self._started = None
        self._by_press = False
        self._kept = False

    def read(self, *, by_press):
        """Read when `needs_read` says so, and return whether the read that answers this call kept a new
        one. The time of asking is noted before the lock is taken, and the start before the read, so a
        read that raises counts as one that failed."""
        asked = self._clock()
        with self._lock:
            if needs_read(self._started, self._by_press, asked):
                self._started, self._by_press, self._kept = self._clock(), by_press, False
                self._kept = self._read()
            return self._kept


def run_home_in(checkout):
    """The `run_home` of the home source: runs the command's first word as `<checkout>/scripts/<word>`
    with the rest of its argv, in the checkout, with the caller's own environment (the Home scripts
    need it for `gh`). Only the commands of HOME_READS and HOME_COST_READ run; any other argv gives
    `(1, None)`. The cost command has its own, longer limit."""
    def run_home(argv):
        kind = home_read_kind(argv)
        if kind is None:
            return (1, None)
        command = [os.path.join(checkout, "scripts", argv[0]), *argv[1:]]
        if kind == KIND_COST:
            return run_command(command, cwd=checkout, limit_seconds=COST_RUN_SECONDS)
        return run_command(command, cwd=checkout)

    return run_home


def poll_once(env, run_home, read_checkout, kept, now, *, clock=None):
    """One poll: read every Home command, stamped with `now`, and keep what `remember` carries.
    A refused setting or an unreadable source is a failed poll: nothing is kept and the next poll
    runs. Returns whether the read was kept."""
    try:
        fresh = read_all(env, run_home, time_text(now))
    except (SourceRefused, Unreadable):
        return False
    kept.merge(fresh, clock if clock is not None else lambda: now, checkout=read_checkout())
    return True


def poll_loop(poll, wait):
    """Call `poll`, then `wait()`, until `wait()` is true: the first poll is at once."""
    while True:
        poll()
        if wait():
            return


def _start_poller(poll, stop, interval_seconds):
    thread = threading.Thread(target=poll_loop, args=(poll, lambda: stop.wait(interval_seconds)), daemon=True)
    thread.start()
    return thread


def start_poller(poll, stop):
    """Start the regular poller."""
    return _start_poller(poll, stop, POLL_SECONDS)


def start_cost_poller(poll, stop):
    """Start the independent cost poller."""
    return _start_poller(poll, stop, COST_POLL_SECONDS)


def whole_seconds():
    return int(time.time())


def screens(kept, now):
    """The Now and Work views, checkout line and picture, from one snapshot at `now`."""
    reads, (commit, behind) = kept.snapshot()
    picture = current_picture(reads, now, SAMPLE_KINDS)
    now_screen = now_view(picture[KIND_BOTH], now)
    work_screen = work_view(picture[KIND_BOTH], picture[KIND_PLAN], now)
    return now_screen, work_screen, checkout_line(commit, behind), picture


def render_screen(name, kept, now, *, answers_notice=None, can_recheck=False, rechecked=None,
                  post_notice=None, give_secret=False):
    """The HTML of the screen `name` (`now` or `work`); needs an application context. `rechecked` is
    `(success, rows seen)` for the page after a press: its result line comes from the view shown."""
    now_screen, work_screen, line, picture = screens(kept, now)
    good = picture[KIND_BOTH]["good"]
    view = now_screen if name == "now" else work_screen
    cost = None
    if name == "work":
        cost = work_cost(picture[KIND_COST], view["shown_tickets"])
    result = None if rechecked is None else recheck_result(rechecked[0], now_screen, rechecked[1])
    return render_template(f"{name}.html", page=name, view=view, nav_count=now_screen["count"], checkout=line,
                           repo=good[3]["repo"] if good is not None else None,
                           answers_notice=answers_notice, can_recheck=can_recheck, result=result, cost=cost,
                           post_notice=post_notice, give_secret=give_secret)


def _unread_ticket(number):
    """The default reader for an app without a ticket source."""
    return 1, None


def _missing_log():
    return "missing", b""


def _header_values(name):
    # WSGI combines repeat header lines with commas. Neither allowed header value contains one.
    return tuple(value for line in request.headers.getlist(name) for value in line.split(","))


def _host_as_sent():
    return request.environ.get(RAW_HOST_HEADER, request.headers.get("Host"))


def create_app(port, kept, clock, design=DESIGN, *, read_ticket=_unread_ticket,
               source=SOURCE_SAMPLE, run_answer=None, read_log=_missing_log, remote=None, recheck=None, secret=None):
    """The Flask app for `port` with a clock in whole seconds and readers for tickets and the log.
    `remote` is `None` or the host from `remote_of`. `recheck` is `None`, for no button, or a callable
    with no argument that reads the feeds again and returns whether the read was kept."""
    app = Flask(__name__, static_folder=None)
    app.jinja_env.filters["safe_link"] = safe_url
    app.jinja_env.filters["ticket_number"] = ticket_number
    for words in (comment_heading, other_repository, pull_state, row_parts, since_text, text_below_heading):
        app.jinja_env.filters[words.__name__] = words
    stylesheet = (design / "fell.css").read_bytes()
    font = base64.b64decode((design / "fonts" / "manrope.woff2.b64").read_bytes())
    ticket_lock = threading.Lock()
    last_good = {}
    token_lock = threading.Lock()
    issued = {}

    def admits(host):
        return admitted(host, port, remote, *(request.headers.get(name) for name in FORWARDING_HEADERS))

    def has_key():
        return post_allowed(source, secret, one_value(request.cookies.getlist(KEY_COOKIE)))

    @app.before_request
    def only_admitted():
        # `request.host` falls back to the bind address when the header is missing.
        if not admits(request.headers.get("Host")):
            return Response("", status=403)
        # The path too: a method the recheck route does not take has no endpoint.
        sends_as_sent = request.endpoint in ("ticket_page", "ticket_answer") or request.path in (RECHECK_PATH, KEY_PATH)
        if sends_as_sent and not admits(_host_as_sent()):
            return Response("", status=403)
        if needs_secret(request.method, request.endpoint) and not has_key():
            return Response(refusal_line(secret) + "\n", status=403, mimetype="text/plain")
        return None

    @app.after_request
    def answer_headers(response):
        response.headers["Content-Security-Policy"] = FRAMING_POLICY
        if g.get("ticket_response"):
            response.headers["Cache-Control"] = "no-store"
        if g.get("new_browser"):
            response.set_cookie(BROWSER_COOKIE, g.new_browser, httponly=True, samesite="Strict", path="/")
        if g.get("answers_seen") is not None:
            response.set_cookie(ANSWERS_SEEN_COOKIE, str(g.answers_seen), max_age=ANSWERS_SEEN_SECONDS,
                                httponly=True, samesite="Lax", path="/")
        return response

    @app.get("/")
    def root():
        return redirect("/now")

    @app.get(KEY_PATH)
    def key_page():
        now_screen, _, line, _ = screens(kept, clock())
        return render_template("key.html", notice=key_notice(source, secret), nav_count=now_screen["count"],
                               checkout=line)

    @app.post(KEY_PATH)
    def give_key():
        notice = key_notice(source, secret)
        if notice is not None:
            return Response(notice + "\n", status=403, mimetype="text/plain")
        if not from_page(_header_values("Origin"), _header_values("Sec-Fetch-Site"),
                         _host_as_sent(), origin_required=True):
            return Response("The secret was refused: the request did not come from this page.\n",
                            status=403, mimetype="text/plain")
        if request.mimetype != "application/x-www-form-urlencoded":
            abort(415)
        # A body without a declared length needs one byte to detect overflow.
        request.max_content_length = KEY_BODY_BYTES + (request.content_length is None)
        if len(request.get_data()) > KEY_BODY_BYTES:
            abort(413)
        if not post_allowed(source, secret, typed_secret(one_value(request.form.getlist("secret")))):
            return Response("Fell did not receive the right secret.\n", status=403, mimetype="text/plain")
        response = redirect("/now", code=303)
        response.set_cookie(KEY_COOKIE, secret, max_age=KEY_COOKIE_SECONDS, httponly=True, samesite="Lax", path="/")
        return response

    def render_now(rechecked=None):
        now = clock()
        view = answer_log_view(read_log(), request.cookies.get(ANSWERS_SEEN_COOKIE), now)
        notice = form_notice(secret) if recheck is not None and not has_key() else None
        return render_screen("now", kept, now, answers_notice=view["notice"], can_recheck=recheck is not None,
                             rechecked=rechecked, post_notice=notice, give_secret=bool(secret))

    @app.get("/now")
    def now_page():
        return render_now()

    def now_recheck():
        if request.mimetype != "application/x-www-form-urlencoded":
            abort(415)
        request.max_content_length = ANSWER_BODY_BYTES + 1
        body = request.get_data()
        if len(body) > ANSWER_BODY_BYTES:
            abort(413)
        if not recheck_allowed(_header_values("Origin"), _header_values("Sec-Fetch-Site"), _host_as_sent()):
            return Response(RECHECK_REFUSED + "\n", status=403, mimetype="text/plain")
        try:
            body.decode("utf-8")
        except UnicodeDecodeError:
            abort(400)
        rows = seen_rows(request.form.getlist("seen"), request.form.getlist("seen_title"))
        if rows is None:
            abort(400)
        try:
            success = recheck()
        except Exception:
            app.logger.exception("the recheck's read failed")
            success = False
        response = Response(render_now((success, rows)), mimetype="text/html")
        response.headers["Cache-Control"] = "no-store"
        return response

    if recheck is not None:
        app.add_url_rule(RECHECK_PATH, view_func=now_recheck, methods=["POST"], merge_slashes=False)

    @app.get("/work")
    def work_page():
        return render_screen("work", kept, clock())

    @app.get("/answers")
    def answers_page():
        now = clock()
        view = answer_log_view(read_log(), request.cookies.get(ANSWERS_SEEN_COOKIE), now)
        now_screen, _, line, _ = screens(kept, now)
        page = render_template("answers.html", page="answers", view=view, nav_count=now_screen["count"], checkout=line)
        g.answers_seen = view["total"]
        return page

    def render_ticket(requested, read, now, answer=None):
        nonlocal last_good, issued
        if answer is None:
            answer = {}
        token = None
        notice = None if has_key() else form_notice(secret)
        if answer.get("kind") != "posted" and notice is None:
            browser = request.cookies.get(BROWSER_COOKIE)
            if needs_new_browser(browser):
                browser = g.new_browser = g.get("new_browser") or secrets.token_urlsafe(TOKEN_RANDOM_BYTES)
            token = secrets.token_urlsafe(TOKEN_RANDOM_BYTES)
        now_screen, work_screen, line, picture = screens(kept, now)
        plan, waits = ticket_joins(requested, picture[KIND_PLAN], picture[KIND_BOTH], now_screen)
        with ticket_lock:
            view = ticket_view(read, last_good.get(requested), plan, waits, now, number=requested)
            last_good = remember_ticket(last_good, requested, view["good_read"])
        page = render_template(
            "ticket.html", page="ticket", view=view, work=work_screen,
            nav_count=now_screen["count"], checkout=line,
            answer=answer, token=token, sample_answer=source == SOURCE_SAMPLE,
            cost=ticket_cost(picture[KIND_COST], requested),
            post_notice=notice, give_secret=bool(secret),
        )
        if token is not None:
            with token_lock:
                issued = remember_token(issued.copy(), token, browser, requested, TOKEN_CAP)
        return page

    def read_requested_ticket(requested):
        if not ticket_read_allowed(_header_values("Sec-Fetch-Site")):
            return None
        return read_ticket(requested)

    @app.get("/ticket/<number>", merge_slashes=False)
    def ticket_page(number):
        requested = ticket_number(number)
        if requested is None:
            abort(404)
        g.ticket_response = True
        read = read_requested_ticket(requested)
        return render_ticket(requested, read, clock())

    @app.post("/ticket/<number>/answer", merge_slashes=False)
    def ticket_answer(number):
        nonlocal issued
        requested = ticket_number(number)
        if requested is None:
            abort(404)
        g.ticket_response = True
        if request.mimetype != "application/x-www-form-urlencoded":
            abort(415)
        request.max_content_length = ANSWER_BODY_BYTES + 1
        if len(request.get_data()) > ANSWER_BODY_BYTES:
            abort(413)
        text = request.form.get("text")
        status = 200
        may_have_posted = False
        read_attempted = False
        read = _unread_ticket(requested)
        link = None
        try:
            decision = repeated_fields(tuple(request.form.getlist("text")), tuple(request.form.getlist("token")))
            if decision is None:
                facts = {
                    "source": source, "number": requested, "port": port,
                    "origin": _header_values("Origin"), "fetch_site": _header_values("Sec-Fetch-Site"),
                    "host": _host_as_sent(), "cookie": request.cookies.get(BROWSER_COOKIE),
                    "token": request.form.get("token"), "text": text,
                }
                with token_lock:
                    decision, issued = decide_and_spend(facts, issued.copy())
            if decision["kind"] == "run":
                result = ("not_started", None, "", "")
                if run_answer is not None:
                    try:
                        result = run_answer(requested, decision["text"])
                    except AnswerStarted:
                        may_have_posted = True
                        raise
                may_have_posted = answer_may_have_posted(result[0])
                kind, message, link = answer_result(*result)
                answer = {"kind": kind, "message": message, "link": link, "text": text}
            else:
                status = decision.get("status", 200)
                answer = {"text": text, **decision}
            read_attempted = True
            read = read_requested_ticket(requested)
            return render_ticket(requested, read, clock(), answer), status
        except Exception:
            answer = {"text": text, "link": link, **answer_failure(may_have_posted)}
            if not read_attempted:
                try:
                    read = read_requested_ticket(requested)
                except Exception:
                    read = _unread_ticket(requested)
            try:
                now = clock()
            except Exception:
                now = whole_seconds()
            try:
                return render_ticket(requested, read, now, answer), 500
            except Exception:
                failed_read = None if read is None else _unread_ticket(requested)
                return render_ticket(requested, failed_read, now, answer), 500

    @app.get("/assets/fell.css")
    def css():
        return Response(stylesheet, mimetype="text/css")

    @app.get("/assets/manrope.woff2")
    def manrope():
        # The type is named here: the machine's own table of types is not trusted.
        return Response(font, content_type="font/woff2")

    return app


class FellRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        # Log the path without query values.
        path = getattr(self, "path", None)
        if path is None:
            self.log("info", "HTTP request %s %s", code, size)
        else:
            try:
                self.path = path.partition("?")[0]
                super().log_request(code, size)
            finally:
                self.path = path

    def send_error(self, code, message=None, explain=None):
        # HTTP parsing errors use the status text, without echoing the request line.
        super().send_error(code)

    def make_environ(self):
        environ = super().make_environ()
        # Werkzeug uses an absolute request target's authority as HTTP_HOST.
        headers = self.headers.get_all("Host") or ()
        environ[RAW_HOST_HEADER] = ",".join(headers) if headers else None
        return environ


def run_server(app, host, port):
    """Serve `app` on `host:port` until stopped, on the plain Werkzeug server: it starts nothing that
    restarts the process or lets a visitor run code, whatever the environment says."""
    make_server(host, port, app, threaded=True, request_handler=FellRequestHandler).serve_forever()


def _say(stream, line):
    stream.write(line + "\n")


def _read_sample(env):
    """(reads, now) of the sample folder: the manifest's reads and its own `now` as seconds."""
    reads = read_all(env, run_command, "")
    manifest = read_json(os.path.join(sample_folder(env), "reads.json"), "reads.json")
    return reads, parse_time(manifest["now"])


def _load_secret(source, path):
    path, problem = secret_file_path(source, path)
    if path is None:
        return None, problem
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except FileNotFoundError:
        return None, None
    except OSError:
        return None, "Fell did not start: FELL_SECRET_FILE could not be opened."
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "Fell did not start: FELL_SECRET_FILE must be a regular file."
        with open(fd, "rb", buffering=0, closefd=False) as stream:
            return secret_from_bytes(stream.read(SECRET_FILE_BYTES))
    except OSError:
        return None, "Fell did not start: FELL_SECRET_FILE could not be read."
    finally:
        os.close(fd)


def main(argv, env, out, err, run=run_server):
    """Run one command line; returns the exit code (see the module docstring). `run(app, host, port)`
    serves the app."""
    ticket_page = len(argv) == 3 and argv[:2] == ["page", "ticket"] and ticket_number(argv[2]) is not None
    if not ticket_page and argv not in (["serve"], ["page", "now"], ["page", "work"], ["page", "answers"]):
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
    remote, problem = remote_of(env)
    if problem is not None:
        _say(err, f"fell: {problem}")
        return EXIT_SETTING
    checkout = env.get("FELL_HOME_CHECKOUT")
    if source == SOURCE_HOME and not checkout:
        _say(err, "fell: FELL_SOURCE is 'home' but FELL_HOME_CHECKOUT is not set; set it to the folder of a Home checkout")
        return EXIT_SETTING
    stops = Stops()
    previous = {}
    armed, interrupted = True, False

    def on_signal(number, frame):
        nonlocal interrupted
        # Noted before anything is decided, so a signal that interrupts this handler cannot lose it.
        stops.note(signal.Signals(number).name)
        # The main thread is interrupted once: a later stop must not cut a kill or a wait short.
        if armed and not interrupted:
            interrupted = True
            raise KeyboardInterrupt

    try:
        try:
            if threading.current_thread() is threading.main_thread():
                for number in STOP_SIGNALS:
                    handler = signal.getsignal(number)
                    if handler not in (signal.SIG_IGN, None):
                        previous[number] = handler
                        signal.signal(number, on_signal)
            code = _run_command_line(argv, env, out, err, run, source, port, remote, checkout, ticket_page, stops)
        finally:
            armed = False
    except KeyboardInterrupt:
        if not stops.count:
            raise
    finally:
        armed = False
        try:
            if stops.count:
                stops.finish(err)
        finally:
            for number, handler in previous.items():
                signal.signal(number, handler)
    if stops.count:
        return EXIT_OK if argv == ["serve"] else EXIT_STOPPED
    return code


def _run_command_line(argv, env, out, err, run, source, port, remote, checkout, ticket_page, stops):
    """The work of one checked command line, run while `main` holds the stop handlers."""
    secret, problem = _load_secret(source, env.get("FELL_SECRET_FILE"))
    if problem is not None:
        _say(err, f"fell: {problem}")
        return EXIT_SETTING
    if argv == ["serve"] and source == SOURCE_HOME and secret is None:
        _say(err, f"fell: {NO_SECRET}")
    kept = Kept()
    poll = None
    run_answer = None
    if source == SOURCE_HOME:
        run_home = run_home_in(checkout)
        run_answer = run_answer_in(checkout, ANSWER_RUN_SECONDS, stops)
        read_ticket = run_ticket_in(checkout, TICKET_RUN_SECONDS, stops)

        def read_home():
            return poll_once(env, run_home, lambda: checkout_state(checkout), kept, whole_seconds(),
                             clock=whole_seconds)

        def poll_cost():
            fresh = read_cost(run_home, time_text(whole_seconds()))
            kept.merge([fresh], whole_seconds)

        gate = ReadGate(read_home, time.monotonic)

        def poll():
            gate.read(by_press=False)

        clock = whole_seconds
    else:
        try:
            reads, sample_now = _read_sample(env)
        except Unreadable as error:
            _say(err, f"fell: sample could not be read: {error}")
            return EXIT_UNREADABLE
        kept.update(reads, (None, None))
        read_ticket = sample_ticket_reader(sample_folder(env))

        def clock():
            return sample_now

        def read_sample():
            return poll_once(env, run_command, lambda: (None, None), kept, sample_now)

        gate = ReadGate(read_sample, time.monotonic)

    folder = log_folder(env, source)
    app = create_app(port, kept, clock, read_ticket=read_ticket, source=source, run_answer=run_answer,
                     read_log=lambda: read_answer_log(folder), remote=remote,
                     recheck=lambda: gate.read(by_press=True), secret=secret)
    if argv[0] == "page":
        if poll is not None:
            poll()
            if ticket_page or argv[1] == "work":
                poll_cost()
        path = f"/ticket/{argv[2]}" if ticket_page else f"/{argv[1]}"
        with app.test_request_context(path):
            page = app.dispatch_request()
        out.write(page)
        return EXIT_OK
    stop = threading.Event()
    if poll is not None:
        start_poller(poll, stop)
        start_cost_poller(poll_cost, stop)
    try:
        run(app, HOST, port)
    except OSError as error:
        _say(err, f"fell: cannot serve on {HOST}:{port} ({error.strerror})")
        return EXIT_SETTING
    finally:
        stop.set()
    return EXIT_OK


def _settle_stderr():
    """After a stop, point standard error at the null device once everything is said. When its reader is gone, buffered
    text (a request's log line, from a thread still running) would otherwise fail again at interpreter exit
    and make the exit status 120."""
    try:
        sys.stderr.flush()
    except (AttributeError, OSError, ValueError):
        pass
    try:
        null = os.open(os.devnull, os.O_WRONLY)
        os.dup2(null, sys.stderr.fileno())
        os.close(null)
    except (AttributeError, OSError, ValueError):
        pass


if __name__ == "__main__":
    status = main(sys.argv[1:], os.environ, sys.stdout, sys.stderr)
    # Only a stopped run: `serve` ends with 0 only when stopped. Elsewhere standard error must stay, to say
    # why a page could not be printed.
    if status == EXIT_STOPPED or (sys.argv[1:] == ["serve"] and status == EXIT_OK):
        _settle_stderr()
    sys.exit(status)
