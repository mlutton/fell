#!/bin/sh
# The one command that says "this change is sound". Run it before handing work off; the hosted
# job runs the same file and nothing else. No arguments (any argument prints a usage line and
# exits 3); run it from anywhere.
#
# Stages, in order, stopping at the first that fails:
#   lint     checks/check_lint.py with Ruff, once per invocation
#   imports  tests/by_value/test_every_import_resolves.py alone: every module under fell/
#            imports, and every import written inside a function resolves
#   core     tests/by_value/test_the_core_has_no_effects.py alone (the shared check; fell's data
#            is tests/by_value/core_check_data.json: root, core folder, core modules, allowed names)
#   tests    $PYTHON checks/run_tests.py (the whole suite: tests/by_value, which may start no process,
#            socket or thread, then tests/with_effects; it runs the two above again, which is accepted)
#   tests on X.Y   the same whole suite once more for each other version in checks/python-versions
#            (the file lists one version today, so there is none)
# Each prints "<stage>: passed" or "<stage>: failed" (a failed stage's own output goes to
# standard error), then a last line "check: passed" or "check: failed: <stage>". After a tests
# stage that finishes, passed or failed, it prints the runner's "time: <path> <seconds> s" lines (CPU seconds a file
# took; a file over its limit fails the stage with a "slow:" line).
# Each runs in a subshell under `ulimit -f 200000` and `ulimit -v 4000000`, and under `timeout`.
#
# checks/python-versions names the supported versions, one X.Y a line (3.14 only); the hosted workflow
# reads the same file and runs one job per version. The first pass runs on the interpreter $PYTHON
# names (python3 when unset), resolved once with `command -v`. A listed version's interpreter is pythonX.Y on PATH,
# else what `uv python find` finds installed (nothing is downloaded). Every one is looked for
# before the first stage; one that is missing ends the check with exit 2, never a skip.
#
# Flask is pinned with hashes in checks/requirements.txt. Without
# FELL_CHECK_ONE_PYTHON the check needs uv: it makes one virtual environment for $PYTHON (the
# first pass) and one for each other listed version, in a temporary folder that is removed on exit,
# and installs the file into each with `uv pip install --require-hashes --compile-bytecode`, before
# the first stage. `uv` writes no bytecode unless told to, and the stages and the tests run Python
# under -B, so without the flag every start of Fell in the tests would compile Flask from source. An
# install's own output goes to a file in that folder, never to this output. A first run on a
# machine needs the network once; a later run on a machine with uv's cache does not.
# FELL_CHECK_ONE_PYTHON=1 (the hosted job, one per version, which installs the same file with
# pip first) makes no environment and needs no uv: it runs only $PYTHON, which must import flask,
# and whose version must be in the file; when the file lists another version, a line says it was not run.
#
# Needs every listed Python (PYTHON overrides python3 for the first pass), sh and coreutils, and
# uv (except with FELL_CHECK_ONE_PYTHON=1). Lint needs git and Ruff 0.14.10 (via RUFF or PATH).
#
# A test stage that ran no tests (no "Ran N tests" line, or N of 0) fails. Python's unittest
# exits 5 after running nothing; this line does not rest on that.
#
# Time budget: 300 seconds per stage, for a slow hosted runner.
#
# Exit codes:
#   0  every stage passed
#   1  a stage failed (the last line names it)
#   2  the check could not run (a limit cannot be set, Python is under 3.14, no timeout, no uv, no
#      version list, a listed Python is missing, Flask could not be installed, or in one-version
#      mode $PYTHON is not listed or has no Flask, or lint could not run); one line says why
#   3  an argument was given

BUDGET_SECONDS=300
FILE_BLOCKS=200000
ADDRESS_KB=4000000

if [ "$#" -gt 0 ]; then
    echo "usage: ./checks/all.sh   (no arguments)" >&2
    exit 3
fi

PYTHON=${PYTHON:-python3}
root=$(cd "$(dirname "$0")/.." && pwd) || { echo "check: could not run: cannot find the repository root"; exit 2; }
cd "$root" || { echo "check: could not run: cannot enter $root"; exit 2; }

resolved=$(command -v "$PYTHON") || {
    echo "check: could not run: $PYTHON is missing or is older than Python 3.14"
    exit 2
}
PYTHON=$resolved
if ! "$PYTHON" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 14) else 1)' 2>/dev/null; then
    echo "check: could not run: $PYTHON is missing or is older than Python 3.14"
    exit 2
fi
command -v timeout >/dev/null 2>&1 || { echo "check: could not run: timeout is not installed"; exit 2; }
(ulimit -f "$FILE_BLOCKS" && ulimit -v "$ADDRESS_KB") 2>/dev/null || {
    echo "check: could not run: the file-size or address-space limit cannot be set, because this shell's own limit is lower; raise it or start a shell without it"
    exit 2
}
if [ "${FELL_CHECK_ONE_PYTHON:-}" != 1 ]; then
    command -v uv >/dev/null 2>&1 || {
        echo "check: could not run: uv is not installed; the check needs it to install Flask from checks/requirements.txt"
        exit 2
    }
fi

# Succeeds, printing X.Y, when $1 runs as a Python.
minor_of() {
    "$1" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null
}
# Prints the path of a Python of version $1, or fails.
find_python() {
    found=$(command -v "python$1") && [ "$(minor_of "$found")" = "$1" ] && { echo "$found"; return 0; }
    command -v uv >/dev/null 2>&1 || return 1
    found=$(uv python find --no-python-downloads --system "$1" 2>/dev/null) &&
        [ "$(minor_of "$found")" = "$1" ] && echo "$found"
}

versions=$(cat checks/python-versions 2>/dev/null)
[ -n "$(printf '%s' "$versions" | tr -d '[:space:]')" ] || { echo "check: could not run: checks/python-versions is missing or empty"; exit 2; }
mine=$(minor_of "$PYTHON")
others=
if [ "${FELL_CHECK_ONE_PYTHON:-}" = 1 ]; then
    printf '%s\n' "$versions" | grep -qxF "$mine" || {
        echo "check: could not run: $PYTHON is Python $mine, which checks/python-versions does not list"
        exit 2
    }
else
    for version in $versions; do
        [ "$version" = "$mine" ] && continue
        interpreter=$(find_python "$version") || {
            echo "check: could not run: Python $version is not installed; install it with: uv python install $version"
            exit 2
        }
        others="$others$version=$interpreter
"
    done
fi

# One "X.Y=path" a line; split on newlines only, so a path with a space stays whole.
IFS='
'
set -f
host_python=$PYTHON
workdir=$(mktemp -d) || { echo "check: could not run: cannot make a temporary folder"; exit 2; }
# The folder holds the environments and the stages' output. The shell script removes it with
# Python, so that no recursive removal is spelled out here; a failed removal is ignored.
trap '"$host_python" -c "import shutil, sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$workdir"' EXIT
output="$workdir/stage-output"

# Prints the python of a new environment with Flask installed from checks/requirements.txt, made
# from interpreter $1 (version $2), else fails; what uv prints goes to a file in $workdir.
make_environment() {
    folder="$workdir/environment-$2"
    {
        timeout "$BUDGET_SECONDS" uv venv --quiet --no-python-downloads --python "$1" "$folder" &&
            timeout "$BUDGET_SECONDS" uv pip install --quiet --compile-bytecode --python "$folder/bin/python" --require-hashes -r "$root/checks/requirements.txt"
    } >"$workdir/install-$2.log" 2>&1 || return 1
    echo "$folder/bin/python"
}
# Ends the check with exit 2 and one line when Flask cannot be installed for version $1.
could_not_install() {
    echo "check: could not run: Flask could not be installed for Python $1 (it needs the network once, or uv's cache, and the hashes in checks/requirements.txt to match); see checks/requirements.txt"
    exit 2
}

if [ "${FELL_CHECK_ONE_PYTHON:-}" = 1 ]; then
    "$PYTHON" -c 'import flask' >/dev/null 2>&1 || {
        echo "check: could not run: Flask is not installed for $PYTHON; run: $PYTHON -m pip install --require-hashes -r checks/requirements.txt"
        exit 2
    }
else
    # Every environment is made before the first stage, so a failed install is never a partial run.
    first=$(make_environment "$PYTHON" "$mine") || could_not_install "$mine"
    made=
    for other in $others; do
        version=${other%%=*}
        interpreter=$(make_environment "${other#*=}" "$version") || could_not_install "$version"
        made="$made$version=$interpreter
"
    done
    PYTHON=$first
    others=$made
fi

# Prints the runner's time lines from the last stage's output.
show_times() {
    grep '^time: ' "$output" || true
}

stage() {
    name=$1
    shift
    (
        ulimit -f "$FILE_BLOCKS" && ulimit -v "$ADDRESS_KB" || exit 125
        exec timeout "$BUDGET_SECONDS" "$PYTHON" -B "$@"
    ) >"$output" 2>&1
    code=$?
    ran=$(sed -n 's/^Ran \([0-9][0-9]*\) tests\{0,1\} in .*/\1/p' "$output" | tail -n 1)
    if [ "$code" -eq 0 ] && [ "${ran:-0}" -gt 0 ]; then
        echo "$name: passed"
        show_times
        return 0
    fi
    echo "$name: failed"
    grep -v '^time: ' "$output" >&2
    show_times
    if [ "$code" -eq 0 ]; then
        echo "check: failed: $name (no tests ran)"
    elif [ "$code" -eq 124 ]; then
        echo "check: failed: $name (timed out after $BUDGET_SECONDS seconds)"
    else
        echo "check: failed: $name"
    fi
    exit 1
}

(
    ulimit -f "$FILE_BLOCKS" && ulimit -v "$ADDRESS_KB" || exit 125
    exec timeout "$BUDGET_SECONDS" "$PYTHON" -B checks/check_lint.py
) >"$output" 2>&1
case $? in
    0) echo "lint: passed" ;;
    2) IFS= read -r reason < "$output"
       printf 'check: could not run: lint: %s\n' "${reason#ruff: could not run: }" >&2
       exit 2 ;;
    *) echo "lint: failed"
       cat "$output" >&2
       echo "check: failed: lint"
       exit 1 ;;
esac

stage imports -m unittest discover -s tests/by_value -p test_every_import_resolves.py
stage core -m unittest discover -s tests/by_value -p test_the_core_has_no_effects.py
stage tests checks/run_tests.py
for other in $others; do
    PYTHON=${other#*=}
    stage "tests on ${other%%=*}" checks/run_tests.py
done
if [ "${FELL_CHECK_ONE_PYTHON:-}" = 1 ] && [ -n "$(printf '%s\n' "$versions" | grep -vxF "$mine")" ]; then
    echo "other listed versions: not run (FELL_CHECK_ONE_PYTHON=1)"
fi
echo "check: passed"
