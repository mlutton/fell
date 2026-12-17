"""The sample data's command line and its reader: the shell around `fell.core`'s checks.

    python3 -m fell.shell.sample check [DIR]    check the sample folder (default: FELL_SAMPLE_DIR, else `sample`)
    python3 -m fell.shell.sample source         print the source the setting FELL_SOURCE picks

`check` reads the folder, hands the parsed files to the core's checks, prints one line per
problem, and last `sample ok: <R> reads, 0 problems` or `sample refused: <P> problems`.

Exit codes:

- 0: ok (`check` found no problem; `source` printed `source: sample` or `source: home`)
- 1: problems found (`check`), or FELL_SOURCE is unset or not one of the two allowed values
  (`source`, one line on standard error)
- 2: the sample could not be read: the folder or a required file is missing, a file is over
  100000 bytes, is not UTF-8, is not JSON, or holds a duplicate key (one line on standard error)
- 3: usage

If the output stream cannot be written (closed, full, a pipe that went away) the command ends with
a traceback or a shell's 120 and a non-zero exit, none of the codes above; it never prints `sample ok`
in that case. This is a known gap, accepted for an environment that is not Fell's.

`read_all(env, run_home, now)` is what the reader calls. It never starts a Home command itself:
for the sample it reads the manifest's files, and for `home` it calls the `run_home` it was handed
once per command. The real `run_home` is `run_command`. A setting that is unset or not allowed raises
`SourceRefused`; the shell never falls back to Home.
"""

import json
import os
import stat
import subprocess
import sys

from fell.core.sample_check import NOT_JSON, consistency_problems, coverage_problems, manifest_problems
from fell.core.shapes import FILE_OF_KIND, KIND_READS, SAMPLE_KINDS, parse_time, plain_file_name, shape_problems
from fell.core.source import HOME_READS, SOURCE_HOME, sample_folder, source_of

MAX_FILE_BYTES = 100000
RUN_SECONDS = 120
EXIT_OK, EXIT_PROBLEMS, EXIT_UNREADABLE, EXIT_USAGE = 0, 1, 2, 3


class SourceRefused(Exception):
    """FELL_SOURCE is unset or not an allowed value; the message is the one line to show."""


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
    except ValueError as error:
        raise Unreadable(f"{name}: is not usable JSON ({error})") from error


def _is_regular(path):
    """True for a regular file (not a link, folder or anything else); False when it cannot be looked at."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def load_folder(folder):
    """({file name: parsed JSON or NOT_JSON} for every file but reads.json, the manifest), else Unreadable.

    A folder entry that is not a regular file is named with a trailing `/` and holds NOT_JSON, so
    the core reports it. The manifest and the three kind files are required.
    """
    try:
        names = sorted(os.listdir(folder))
    except OSError as error:
        raise Unreadable(f"{folder}: the sample folder cannot be read ({error.strerror})") from error
    files = {}
    manifest_name = FILE_OF_KIND[KIND_READS]
    for name in names:
        path = os.path.join(folder, name)
        if not name.endswith(".json"):
            files[name] = NOT_JSON
        elif not _is_regular(path):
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
    problems = [f"{FILE_OF_KIND[KIND_READS]}: {line}" for line in shape_problems(KIND_READS, manifest)]
    parsed = {KIND_READS: manifest}
    for kind in SAMPLE_KINDS:
        name = FILE_OF_KIND[kind]
        problems.extend(f"{name}: {line}" for line in shape_problems(kind, files[name]))
        parsed[kind] = files[name]
    if problems:
        return problems, None
    problems.extend(manifest_problems(manifest, files))
    problems.extend(consistency_problems(parsed))
    problems.extend(coverage_problems(parsed, parse_time(manifest["now"])))
    return problems, len(manifest["reads"])


def run_command(argv):
    """(exit code, standard output text) of one Home command; (1, None) when it cannot start or runs too long."""
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=RUN_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return (1, None)
    return (done.returncode, done.stdout)


def read_all(env, run_home, now):
    """Every read of the chosen source, as tuples `(source, at, exit, text or None)`.

    Sample: the manifest's reads in file order, each with its file's text; `now` and `run_home` are
    not used. Home: `run_home(argv)` once per command of HOME_READS, each stamped `now`.
    Raises SourceRefused for a setting that is not allowed and Unreadable for a bad sample.
    """
    source, problem = source_of(env)
    if problem is not None:
        raise SourceRefused(problem)
    if source == SOURCE_HOME:
        reads = []
        for name, argv in HOME_READS:
            code, text = run_home(argv)
            reads.append((name, now, code, text))
        return reads
    folder = sample_folder(env)
    manifest_name = FILE_OF_KIND[KIND_READS]
    manifest = read_json(os.path.join(folder, manifest_name), manifest_name)
    problems = shape_problems(KIND_READS, manifest)
    if problems:
        raise Unreadable(f"{manifest_name}: {problems[0]}")
    reads = []
    for read in manifest["reads"]:
        text = None
        if read["file"] is not None:
            if not plain_file_name(read["file"]):
                raise Unreadable(f"{manifest_name}: {read['file']!r} is not a bare file name")
            text = read_text(os.path.join(folder, read["file"]), read["file"])
        reads.append((read["source"], read["at"], read["exit"], text))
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
