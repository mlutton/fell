"""Check the Git work tree with Ruff and compare findings with its known breaks.

Copy this file byte for byte. Keep repository rules and known breaks at the Git
root. Run with Python 3.11 or later as python3 <path> [--write] [--skip FOLDER]...

Exit codes:
    0  The check completed successfully.
    1  The check found a lint problem.
    2  The check could not run.
    3  The invocation used an unsupported argument.

With --write, record current counts without judging them against the base.
If Ruff finds syntax errors, print each location, exit 1 and leave the list intact.
Repeat --skip FOLDER to omit literal repository-relative folder prefixes ending
in / from both trees, including with --write. A skipped folder is checked by no rule.
"""

import sys

# An import that fails must refuse too: exit 1 would say that lint found a problem.
try:
    import io
    import json
    import os
    import re
    import shutil
    import stat
    import subprocess
    import tempfile
    import tomllib
    from collections import Counter
    from dataclasses import dataclass
    from pathlib import Path, PurePosixPath
except BaseException as error:
    print(f"ruff: could not run: cannot import a module the check needs ({type(error).__name__})", file=sys.stderr)
    sys.exit(2)

SHARED = "ruff-shared.toml"
LOCAL = "ruff.toml"
LIST = "ruff-known-breaks.txt"
SYNTAX = "invalid-syntax"


class Refusal(ValueError):
    """An input the check could not establish."""


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    column: int
    code: str
    message: str

    def output(self):
        return f"ruff: {self.path}:{self.line}:{self.column}: {self.code} {self.message}"


def is_python(path, first_line):
    return path.endswith((".py", ".pyi")) or first_line.startswith(b"#!") and b"python" in first_line


def relative_path(path):
    parsed = PurePosixPath(path)
    return bool(parsed.parts and not parsed.is_absolute() and ".." not in parsed.parts
                and parsed.as_posix() == path and "\0" not in path)


def read_args(args):
    write = False
    folders = []
    remaining = iter(args)
    for arg in remaining:
        if arg == "--write" and not write:
            write = True
        elif arg == "--skip":
            folder = next(remaining, "")
            if folder != folder.strip() or not folder.endswith("/") or not relative_path(folder[:-1]):
                raise Refusal("--skip needs a repository-relative folder ending in / with canonical path segments")
            folders.append(folder)
        else:
            raise Refusal("the arguments are unsupported")
    return write, tuple(folders)


def linted(paths, folders):
    return [path for path in paths if not path.startswith(folders)]


def read_list(source):
    entries = {}
    for number, line in enumerate(source.split("\n"), 1):
        line = line.removesuffix("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        match = re.fullmatch(r"([0-9]{1,9})[ \t]+([A-Z]+[0-9]+)[ \t](.+)", line)
        if match:
            count, code, path = match.groups()
            key = path, code
            if count.strip("0") and relative_path(path) and key not in entries:
                entries[key] = int(count)
                continue
        raise Refusal(f"cannot establish a valid, unique entry on line {number} of {LIST}")
    return entries


def write_list(entries):
    lines = ["# Known lint breaks by count, rule and repository-relative path."]
    for (path, code), count in sorted(entries.items()):
        if "\n" in path or path.endswith("\r"):
            raise Refusal(f"cannot represent a file name on one line in {LIST}")
        lines.append(f"{count} {code} {path}")
    return "\n".join(lines) + "\n"


def check_local(source):
    try:
        settings = tomllib.loads(source)
    except tomllib.TOMLDecodeError:
        raise Refusal(f"cannot read {LOCAL} as TOML") from None
    if settings.get("extend") != SHARED:
        raise Refusal(f'cannot establish extend = "{SHARED}" in {LOCAL}')


def nul_fields(output):
    if not output:
        return []
    if not output.endswith(b"\0"):
        raise Refusal("cannot read a truncated Git record")
    return [os.fsdecode(field) for field in output[:-1].split(b"\0")]


def read_renames(output):
    fields = iter(nul_fields(output))
    renames = {}
    for status in fields:
        if not re.fullmatch(r"(?:[ADTU]|M[0-9]*|[RC][0-9]{1,3})", status):
            raise Refusal("cannot establish the meaning of a Git name-status record")
        path = next(fields, "")
        destination = next(fields, "") if status.startswith(("R", "C")) else path
        if not relative_path(path) or not relative_path(destination):
            raise Refusal("cannot read the paths in a Git name-status record")
        if status.startswith("R"):
            renames[destination] = path
    return renames


def check_ruff_run(code, stderr):
    if code not in (0, 1) or "Failed to lint" in stderr:
        reason = " ".join(stderr.split()) or f"exit {code}"
        raise Refusal(f"cannot establish that Ruff linted the files ({reason})")


def read_findings(source, root, paths, exit_code):
    try:
        rows = json.loads(source)
        if not isinstance(rows, list) or bool(rows) != (exit_code == 1):
            raise ValueError
        findings = []
        for row in rows:
            path = (PurePosixPath(root) / row["filename"]).relative_to(root).as_posix()
            code, message = row["code"], row["message"]
            line, column = row["location"]["row"], row["location"]["column"]
            if (path not in paths or not re.fullmatch(r"(?:[A-Z]+[0-9]+|invalid-syntax)", code)
                    or not isinstance(message, str) or type(line) is not int or type(column) is not int
                    or min(line, column) < 1):
                raise ValueError
            findings.append(Finding(path, line, column, code, message))
        return findings
    except (TypeError, KeyError, ValueError):
        raise Refusal("cannot read Ruff's JSON findings") from None


def merge_findings(*runs):
    merged = {}
    for findings in runs:
        for finding in findings:
            key = finding.path, finding.line, finding.column, finding.code
            merged.setdefault(key, finding)
    return [merged[key] for key in sorted(merged)]


def counts(findings):
    return Counter((finding.path, finding.code) for finding in findings if finding.code != SYNTAX)


def syntax_problems(findings):
    return [finding.output() for finding in findings if finding.code == SYNTAX]


def plan_write(findings, list_exists):
    syntax = syntax_problems(findings)
    if syntax:
        return 1, "\n".join(syntax), None
    entries = counts(findings)
    if not entries and not list_exists:
        return 0, "ruff: nothing to list", None
    return 0, f"ruff: wrote {sum(entries.values())} listed breaks to {LIST}", write_list(entries)


def problems(findings, listed, base, renames):
    have = counts(findings)
    lines = syntax_problems(findings)
    lines.extend(finding.output() for finding in findings if finding.code != SYNTAX
                 and have[finding.path, finding.code] > listed.get((finding.path, finding.code), 0))
    moved = set(renames.values())
    for path, code in sorted(listed):
        count = listed[path, code]
        current = have[path, code]
        old_path = renames.get(path)
        if old_path is None and path not in moved:
            old_path = path
        before = base.get((old_path, code), 0)
        if current < count:
            lines.append(f"ruff: {path} {code}: the list says {count}, the file has {current}")
        if count > before:
            lines.append(f"ruff: {path} {code}: listed {count}, the base has {before}")
    return lines


def git(folder, env, purpose, *args, data=None):
    done = subprocess.run(["git", *args], cwd=folder, env=env, input=data, capture_output=True)
    if done.returncode:
        raise Refusal(f"cannot establish {purpose} with Git")
    return done.stdout


def base_blobs(records):
    """The files to export from a base tree's records, as (path, object id) pairs."""
    blobs = []
    for record in records:
        metadata, tab, name = record.partition("\t")
        fields = metadata.split()
        if not tab or len(fields) != 3 or not relative_path(name):
            raise Refusal("cannot read a record of the base tree")
        mode, kind, oid = fields
        # Links and nested repositories are not linted; the settings come from the work tree.
        if (mode, kind) in (("120000", "blob"), ("160000", "commit")):
            continue
        if (mode, kind) not in (("100644", "blob"), ("100755", "blob")):
            raise Refusal("cannot establish the kind of an entry in the base tree")
        if name not in (SHARED, LOCAL):
            blobs.append((name, oid))
    return blobs


def as_text(raw, name):
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        raise Refusal(f"cannot read {name} as UTF-8") from None


def python_files(root, paths, *, base=False):
    selected = set()
    for name in paths:
        # A repository nested in the tree is listed as a folder, with a slash.
        if name.endswith("/"):
            continue
        if not relative_path(name):
            raise Refusal("cannot establish a repository-relative path from Git")
        path = root / name
        try:
            if not stat.S_ISREG(path.lstat().st_mode) or path.resolve() != path:
                continue
            with path.open("rb") as stream:
                if not is_python(name, b"") and not is_python(name, stream.readline()):
                    continue
                stream.seek(0)
                stream.read().decode("utf-8")
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, UnicodeError) as error:
            if base:
                continue
            raise Refusal(f"cannot read {name} for linting ({type(error).__name__})") from None
        selected.add(name)
    return selected


def lint(root, paths, ruff, env, settings):
    if not paths:
        return []
    runs = []
    for config in settings:
        args = [ruff, "check", "--config", config, "--output-format", "json",
                "--no-cache", "--no-fix", "--no-fix-only", "--"]
        done = subprocess.run(args + [f"./{name}" for name in sorted(paths)],
                              cwd=root, env=env, capture_output=True)
        check_ruff_run(done.returncode, done.stderr.decode("utf-8", "replace"))
        runs.append(read_findings(done.stdout, str(root), paths, done.returncode))
    return merge_findings(*runs)


def export_base(root, env, revision, target, folders):
    # Read blobs directly so archive attributes and checkout filters cannot change the base.
    blobs = dict(base_blobs(nul_fields(git(root, env, "the base tree", "ls-tree", "-rz", revision))))
    paths = linted(blobs, folders)
    if not paths:
        return []
    request = "".join(f"{blobs[name]}\n" for name in paths).encode("ascii")
    contents = io.BytesIO(git(root, env, "the base file contents", "cat-file", "--batch", data=request))
    for name in paths:
        oid = blobs[name]
        header = contents.readline().split()
        if len(header) != 3 or header[:2] != [oid.encode("ascii"), b"blob"]:
            raise Refusal("cannot establish the contents of a base blob")
        size = int(header[2])
        raw = contents.read(size)
        if len(raw) != size or contents.read(1) != b"\n":
            raise Refusal("cannot read a truncated base blob")
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
    return paths


def base_counts(root, git_env, ruff, ruff_env, settings, folders):
    revision = git(root, git_env, "a merge base with origin/main", "merge-base", "HEAD", "origin/main").strip().decode("ascii")
    # Rename detection reads candidate files to compare them, so it is told to leave skipped folders out.
    exclusions = [f":(top,exclude,literal){folder}" for folder in folders]
    renames = read_renames(git(root, git_env, "renames from the base", "diff", "--name-status", "-z", "-M",
                               revision, "--", *exclusions))
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder).resolve()
        paths = export_base(root, git_env, revision, target, folders)
        for config, raw in settings.items():
            (target / config).write_bytes(raw)
        found = lint(target, python_files(target, paths + list(settings), base=True),
                     ruff, ruff_env, settings)
    return counts(found), renames


def replace_list(listing, source):
    # A failed write must leave the existing list intact.
    raw = source.encode("utf-8")
    with tempfile.TemporaryDirectory(dir=listing.parent) as folder:
        pending = Path(folder) / listing.name
        pending.write_bytes(raw)
        pending.replace(listing)


def run(write, folders):
    git_env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    ruff_env = {key: value for key, value in os.environ.items() if not key.startswith("RUFF_")}
    start = Path.cwd()
    ruff = os.environ["RUFF"] if "RUFF" in os.environ else shutil.which("ruff")
    if not ruff:
        raise Refusal("cannot find Ruff via RUFF or PATH")
    ruff = str(start / ruff)
    root = Path(os.fsdecode(git(start, git_env, "a work tree root", "rev-parse", "--show-toplevel").removesuffix(b"\n"))).resolve()
    settings = {SHARED: (root / SHARED).read_bytes()}
    try:
        local = (root / LOCAL).read_bytes()
    except FileNotFoundError:
        if (root / LOCAL).is_symlink():
            raise Refusal(f"cannot read {LOCAL}: it is a link with no target") from None
    else:
        check_local(as_text(local, LOCAL))
        settings[LOCAL] = local
    paths = nul_fields(git(root, git_env, "the work tree file list",
                           "ls-files", "-z", "--cached", "--others", "--exclude-standard"))
    files = python_files(root, linted(paths, folders))
    if not files:
        where = " outside the skipped folders" if folders else ""
        raise Refusal(f"cannot find any Python files in the Git work tree{where}")
    findings = lint(root, files, ruff, ruff_env, settings)
    listing = root / LIST
    if write:
        code, output, updated = plan_write(findings, listing.exists() or listing.is_symlink())
        if updated is not None:
            replace_list(listing, updated)
        print(output)
        return code
    try:
        source = as_text(listing.read_bytes(), LIST)
    except FileNotFoundError:
        source = ""
    listed = read_list(source)
    before, renames = base_counts(root, git_env, ruff, ruff_env, settings, folders) if listed else ({}, {})
    lines = problems(findings, listed, before, renames)
    if lines:
        print(*lines, sep="\n")
        return 1
    print(f"ruff: passed: {len(files)} files, {sum(listed.values())} listed breaks")
    return 0


def main(args):
    try:
        write, folders = read_args(args)
    except Refusal as error:
        print(f"ruff: usage: python3 <path> [--write] [--skip FOLDER]...; lint was not run because {error}",
              file=sys.stderr)
        return 3
    try:
        return run(write, folders)
    except BaseException as error:
        reason = str(error) if isinstance(error, (Refusal, OSError, UnicodeError)) else (
            f"cannot establish a result after an internal {type(error).__name__}")
        print(f"ruff: could not run: {' '.join(reason.splitlines())}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
