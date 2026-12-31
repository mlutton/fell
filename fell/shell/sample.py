"""The sample data's command line and its reader, and the one place that starts a process.

`run_ticket_in` and `run_answer_in` build runners for the Home checkout's Ticket commands. Their commands
start in sessions of their own, so a signal that stops Fell does not reach them: a `Stops` object records
them, and ends or waits for them (the decisions are `fell.core.stopping`).

    python3 -m fell.shell.sample check [DIR]    check the sample folder (default: FELL_SAMPLE_DIR, else `sample`)
    python3 -m fell.shell.sample source         print the source the setting FELL_SOURCE picks

`check` loads the folder (`load_folder`), hands the parsed files to the core's `sample_problems`,
prints one line per problem, and last `sample ok: <R> reads, 0 problems` or `sample refused: <P> problems`.

Exit codes:

- 0: ok (`check` found no problem; `source` printed `source: sample` or `source: home`)
- 1: problems found (`check`), or FELL_SOURCE is unset or not one of the two allowed values
  (`source`, one line on standard error)
- 2: the sample could not be read: the folder or a required file is missing, a required file is a
  link or not a regular file, a file is over 100000 bytes, is not UTF-8, is not JSON, or holds a
  duplicate key (one line on standard error)
- 3: usage

If the output stream cannot be written (closed, full, a pipe that went away) the command ends with
a traceback or a shell's 120 and a non-zero exit, none of the codes above; it never prints `sample ok`
in that case. This is a known gap, accepted for an environment that is not Fell's.

`read_all(env, run_home, now)` is what the reader calls, and hands back reads as `(feed, at, exit,
value)`. It never starts a Home command itself: for the sample it loads the folder the way `check`
does, and for `home` it calls the `run_home` it was handed once per command. The real `run_home` is
`run_command`. A setting that is unset or not allowed raises `SourceRefused`; the shell never falls
back to Home.
"""

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading

from fell.core.answer import answer_argv
from fell.core.picture import NOT_JSON
from fell.core.sample_check import sample_problems, ticket_file_digits
from fell.core.shapes import FILE_OF_KIND, KIND_COST, KIND_READS, SAMPLE_KINDS, plain_file_name, shape_problems
from fell.core.source import HOME_COST_READ, HOME_READS, SOURCE_HOME, sample_folder, source_of, ticket_argv
from fell.core.stopping import (
    ANSWER, TICKET_READ, command_action, end_report, may_start, stops_after, waiting_line,
)

MAX_FILE_BYTES = 100000
RUN_SECONDS = 120
COST_RUN_SECONDS = 600
ANSWER_RUN_SECONDS = 300
STOP_LOOK_SECONDS = 0.05
EXIT_OK, EXIT_PROBLEMS, EXIT_UNREADABLE, EXIT_USAGE = 0, 1, 2, 3


class SourceRefused(Exception):
    """FELL_SOURCE is unset or not an allowed value; the message is the one line to show."""


class AnswerStarted(Exception):
    """An unexpected failure after the answer command started: it may have posted."""


class Unreadable(Exception):
    """A file of the sample could not be read; the message is the one line to show."""


def _duplicate_free(pairs):
    seen = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate key {key!r}")
        seen[key] = value
    return seen


def _no_constant(name):
    raise ValueError(f"{name} is not valid JSON")


def parse_json(text):
    """The value of JSON text; a duplicate key, NaN or Infinity raises ValueError."""
    return json.loads(text, object_pairs_hook=_duplicate_free, parse_constant=_no_constant)


def read_text(path, name):
    """The UTF-8 text of a regular file of at most MAX_FILE_BYTES, else Unreadable."""
    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode):
            raise Unreadable(f"{name}: not a regular file")
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError as error:
        raise Unreadable(f"{name}: cannot be read ({error.strerror})") from error
    if len(data) > MAX_FILE_BYTES:
        raise Unreadable(f"{name}: is over {MAX_FILE_BYTES} bytes")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unreadable(f"{name}: is not UTF-8") from error


def read_json(path, name):
    """The parsed JSON of a file, else Unreadable."""
    try:
        return parse_json(read_text(path, name))
    except (ValueError, RecursionError) as error:
        raise Unreadable(f"{name}: is not usable JSON ({error})") from error


def sample_ticket_reader(folder):
    """A reader for a validated ticket number, using the same file checks as the sample check."""
    def read_ticket(number):
        name = f"ticket-{number}.json"
        try:
            return 0, read_json(os.path.join(folder, name), name)
        except Unreadable:
            return 1, None

    return read_ticket


def _is_regular(path):
    """True for a regular file (not a link, folder or anything else); False when it cannot be looked at."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def load_folder(folder, *, include_tickets=True):
    """({file name: parsed JSON or NOT_JSON} for every file but reads.json, the manifest), else Unreadable.

    A folder entry that is not a regular file is named with a trailing `/` and holds NOT_JSON, so
    the core reports it; but a kind file that is a link or not a regular file is
    refused here, as `<name>: not a regular file`. The manifest and the kind files are required.
    Ticket files are loaded for the sample check, which indexes their values under `parsed["tickets"]`.
    The polled reads skip those files so a bad ticket read can fail on its own page.
    """
    try:
        names = sorted(os.listdir(folder))
    except OSError as error:
        raise Unreadable(f"{folder}: the sample folder cannot be read ({error.strerror})") from error
    files = {}
    manifest_name = FILE_OF_KIND[KIND_READS]
    kind_names = [FILE_OF_KIND[kind] for kind in SAMPLE_KINDS]
    for name in names:
        if not include_tickets and ticket_file_digits(name) is not None:
            continue
        path = os.path.join(folder, name)
        if not name.endswith(".json"):
            files[name] = NOT_JSON
        elif not _is_regular(path):
            if name in kind_names:
                raise Unreadable(f"{name}: not a regular file")
            files[name + "/"] = NOT_JSON
        elif name != manifest_name:
            files[name] = read_json(path, name)
    if manifest_name not in names:
        raise Unreadable(f"{manifest_name}: missing from {folder}")
    for kind in SAMPLE_KINDS:
        if FILE_OF_KIND[kind] not in files:
            raise Unreadable(f"{FILE_OF_KIND[kind]}: missing from {folder}")
    return files, read_json(os.path.join(folder, manifest_name), manifest_name)


def check_folder(folder):
    """(problem lines, number of reads) for a sample folder; raises Unreadable."""
    files, manifest = load_folder(folder)
    return sample_problems(manifest, files)


def run_command(argv, cwd=None, env=None, *, limit_seconds=RUN_SECONDS):
    """(exit code, standard output text) of one command; (1, None) when it cannot start or runs too long.

    `cwd` is the folder it runs in and `env` the environment it gets, each `None` for the caller's own.
    Process starts are kept in this module."""
    try:
        done = subprocess.run(
            list(argv), capture_output=True, text=True, timeout=limit_seconds, check=False, cwd=cwd, env=env
        )
    except (OSError, subprocess.SubprocessError):
        return (1, None)
    return (done.returncode, done.stdout)


def _kill_process_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        process.kill()
        raise


class _Running:
    """One runner's entry in `Stops`: its command once started, and how it ended."""

    def __init__(self, kind, number, limit_seconds):
        self.kind, self.number, self.limit_seconds = kind, number, limit_seconds
        self.process = None
        self.result = None
        self.killed = False
        self.done = threading.Event()


class Stops:
    """The stops asked for and the runners now working.

    `note` is the only thing a signal handler calls. It takes no lock, because the handler can run
    inside a thread that holds it; it appends, so a signal that interrupts another is not lost.
    """

    def __init__(self):
        self._signals = []
        self._lock = threading.RLock()
        self._running = []

    def note(self, signal_name):
        self._signals.append(signal_name)

    @property
    def count(self):
        stops = 0
        for name in tuple(self._signals):
            stops = stops_after(stops, name)
        return stops

    def enter(self, kind, number, limit_seconds):
        """A new entry, or None when a stop has begun."""
        with self._lock:
            if not may_start(self.count):
                return None
            entry = _Running(kind, number, limit_seconds)
            self._running.append(entry)
            return entry

    def start(self, entry, launch):
        """Start the entry's command and record it, or None when a stop has begun. The check, the start and
        the record share the lock that `finish` takes, so a command that started is never missed."""
        with self._lock:
            if not may_start(self.count):
                return None
            entry.process = launch()
            return entry.process

    def leave(self, entry):
        with self._lock:
            self._running.remove(entry)
        entry.done.set()

    def kill(self, entry):
        """Kill the group of the entry's command, when it has one. A command's first process may have ended,
        even been collected, while others of its group run on; the group is killed all the same. `killed`
        is set only when the first process was still uncollected, so an answer that had ended is not
        reported as ended by Fell."""
        with self._lock:
            process = entry.process
            if process is None or entry.killed:
                return
            uncollected = process.returncode is None
            try:
                _kill_process_group(process)
            except OSError:
                return
            entry.killed = uncollected

    def finish(self, err):
        """After a stop has begun: kill each command the core says to kill, wait for every answer runner to
        return, and say on `err` how each answer ended. A line that cannot be written stops nothing."""
        with self._lock:
            entries = list(self._running)
        for entry in entries:
            if command_action(entry.kind, self.count) == "kill":
                self.kill(entry)
        waiting = [entry for entry in entries if entry.kind == ANSWER]
        if waiting and command_action(ANSWER, self.count) == "wait":
            _say_if_possible(err, waiting_line(max(entry.limit_seconds for entry in waiting)))
        while waiting:
            if command_action(ANSWER, self.count) == "kill":
                for entry in waiting:
                    self.kill(entry)
            waiting[0].done.wait(STOP_LOOK_SECONDS)
            for entry in [entry for entry in waiting if entry.done.is_set()]:
                waiting.remove(entry)
                _say_if_possible(err, end_report(entry.number, entry.killed, entry.result, entry.process is not None))


def run_ticket_in(checkout, limit_seconds, stops=None):
    """Build a ticket reader returning (exit code, parsed output), or (1, None) when the
    command cannot start, exceeds the limit in seconds, prints bytes that are not UTF-8, or a stop
    has begun."""
    stops = Stops() if stops is None else stops

    def read_ticket(number):
        command, *arguments = ticket_argv(number)
        entry = stops.enter(TICKET_READ, number, limit_seconds)
        if entry is None:
            return 1, None
        try:
            executable = os.path.join(os.path.abspath(checkout), "scripts", command)
            process = stops.start(entry, lambda: subprocess.Popen(
                [executable, *arguments], cwd=checkout, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                env=os.environ,
            ))
            if process is None:
                return 1, None
            with process:
                try:
                    out, _ = process.communicate(timeout=limit_seconds)
                except subprocess.TimeoutExpired:
                    _kill_process_group(process)
                    return 1, None
            return process.returncode, _parsed_or_not_json(out.decode("utf-8"))
        except (OSError, ValueError):
            return 1, None
        except BaseException:
            # Under `page` a stop interrupts this thread, anywhere after the command was recorded.
            stops.kill(entry)
            raise
        finally:
            stops.leave(entry)

    return read_ticket


def _answer_output(data):
    return (data or b"").decode("utf-8", errors="replace")


def run_answer_in(checkout, limit_seconds, stops=None):
    """Build the runner for an answer. An unexpected failure after the command started raises
    AnswerStarted; one before it is raised as it is. Once a stop has begun it gives `not_started`."""
    stops = Stops() if stops is None else stops

    def run_answer(number, text):
        if not checkout:
            return "not_started", None, "", ""
        # Entered before the folder is made, so a stop waits until the folder is removed.
        entry = stops.enter(ANSWER, number, limit_seconds)
        if entry is None:
            return "not_started", None, "", ""
        try:
            entry.result = run_entered(entry, number, text)
            return entry.result
        finally:
            stops.leave(entry)

    def run_entered(entry, number, text):
        process = None
        try:
            folder = tempfile.mkdtemp()
            file_path = os.path.join(folder, "answer")
            try:
                os.chmod(folder, 0o700)
                descriptor = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    os.fchmod(handle.fileno(), 0o600)
                    handle.write(text.encode("utf-8"))
                command, *arguments = answer_argv(number, file_path)
                executable = os.path.join(os.path.abspath(checkout), "scripts", command)
                try:
                    process = stops.start(entry, lambda: subprocess.Popen(
                        [executable, *arguments], cwd=checkout, stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                        env=os.environ,
                    ))
                except OSError:
                    return "not_started", None, "", ""
                if process is None:
                    return "not_started", None, "", ""
                with process:
                    try:
                        out, err = process.communicate(timeout=limit_seconds)
                    except subprocess.TimeoutExpired as error:
                        _kill_process_group(process)
                        # Use what was captured before the limit. Closing the pipes avoids
                        # waiting for another process to close an inherited pipe.
                        return "timeout", None, _answer_output(error.output), _answer_output(error.stderr)
                    except Exception:
                        _kill_process_group(process)
                        raise
                return "exited", process.returncode, _answer_output(out), _answer_output(err)
            finally:
                # A cleanup failure must not replace a captured result.
                shutil.rmtree(folder, ignore_errors=True)
        except Exception as error:
            if process is not None:
                raise AnswerStarted from error
            raise

    return run_answer


def _parsed_or_not_json(text):
    """The parsed value of a command's printed text; None for no text, NOT_JSON for text that does not parse."""
    if text is None:
        return None
    try:
        return parse_json(text)
    except (ValueError, RecursionError):
        return NOT_JSON


def _listed_value(folder, files, manifest_name, name):
    """The parsed value of the file a read lists, else Unreadable."""
    if not plain_file_name(name):
        raise Unreadable(f"{manifest_name}: {name!r} is not a bare file name")
    if name not in files:
        if name + "/" in files:
            raise Unreadable(f"{name}: not a regular file")
        raise Unreadable(f"{name}: missing from {folder}")
    return files[name]


def _read_home_feed(run_home, name, argv, at):
    code, text = run_home(argv)
    return name, at, code, _parsed_or_not_json(text)


def read_cost(run_home, at):
    """Read the cost feed independently of the regular reads."""
    return _read_home_feed(run_home, KIND_COST, HOME_COST_READ, at)


def read_all(env, run_home, now):
    """Every read of the chosen source, as tuples `(feed, at, exit, value)`.

    `value` is the parsed JSON, `None` when there is no text or no file, and `NOT_JSON` when there
    was text that did not parse. Sample: the manifest's reads in file order, each with the parsed
    file it lists, from the same loader `check` uses but without ticket files; `now` and `run_home`
    are not used. Home:
    `run_home(argv)` once per command of HOME_READS, each stamped `now`, its text parsed.
    Raises SourceRefused for a setting that is not allowed and Unreadable for a bad sample.
    """
    source, problem = source_of(env)
    if problem is not None:
        raise SourceRefused(problem)
    if source == SOURCE_HOME:
        return [_read_home_feed(run_home, name, argv, now) for name, argv in HOME_READS]
    folder = sample_folder(env)
    manifest_name = FILE_OF_KIND[KIND_READS]
    files, manifest = load_folder(folder, include_tickets=False)
    problems = shape_problems(KIND_READS, manifest)
    if problems:
        raise Unreadable(f"{manifest_name}: {problems[0]}")
    reads = []
    for read in manifest["reads"]:
        value = None
        if read["file"] is not None:
            value = _listed_value(folder, files, manifest_name, read["file"])
        reads.append((read["feed"], read["at"], read["exit"], value))
    return reads


def _say(stream, line):
    """Write one line; a control character, or a character the stream's own encoding cannot hold, is shown escaped (`\\u65e5`).

    A key in a file may hold any character, including a lone surrogate; the stream may be UTF-8,
    ASCII or Latin-1. Printing never raises: an encoding Python does not know is treated as ASCII.
    """
    encoding = getattr(stream, "encoding", None) or "utf-8"
    # A control character (a newline or an escape in a key) would split a problem over several lines or
    # steer the terminal: show it escaped too.
    line = "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in line)
    try:
        safe = line.encode(encoding, "backslashreplace").decode(encoding)
    except (LookupError, UnicodeError):
        safe = line.encode("ascii", "backslashreplace").decode("ascii")
    stream.write(safe + "\n")


def _say_if_possible(stream, line):
    """`_say`, for a stream whose terminal or reader may be gone."""
    try:
        _say(stream, line)
        stream.flush()
    except (AttributeError, OSError, ValueError):
        pass


def main(argv, env, out, err):
    """Run one command line; returns the exit code (see the module docstring)."""
    if len(argv) >= 1 and argv[0] == "source" and len(argv) == 1:
        source, problem = source_of(env)
        if problem is not None:
            _say(err, f"fell: source refused: {problem}")
            return EXIT_PROBLEMS
        _say(out, f"source: {source}")
        return EXIT_OK
    if len(argv) in (1, 2) and argv[0] == "check":
        folder = argv[1] if len(argv) == 2 else sample_folder(env)
        try:
            problems, count = check_folder(folder)
        except Unreadable as error:
            _say(err, f"fell: sample could not be read: {error}")
            return EXIT_UNREADABLE
        for line in problems:
            _say(out, line)
        if problems:
            _say(out, f"sample refused: {len(problems)} problems")
            return EXIT_PROBLEMS
        _say(out, f"sample ok: {count} reads, 0 problems")
        return EXIT_OK
    _say(err, "usage: python3 -m fell.shell.sample (check [DIR] | source)")
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], os.environ, sys.stdout, sys.stderr))
