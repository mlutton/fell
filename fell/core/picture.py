"""The current picture of each read: a pure decision on what each feed's newest read says.

`current_picture(reads, now, feeds)` turns a list of reads and the present time into one row per
name in `feeds`, saying whether that feed's information is `fresh`, `stale`, `failed` or not read
at all (`none`). A read is the tuple `(feed, at, exit, value)`: `at` a TIME string, `exit` the code
of the read, `value` the parsed JSON, `None` when the read printed nothing, or `NOT_JSON` when text
that did not parse as JSON was printed. `now` is a whole number of seconds since 1970, not a TIME.

A read whose `at` is not a TIME is left out, as if it were not in the list. The newest of the rest
is the one with the latest `at`; of two at the same `at`, the one later in the list wins. A read
is usable when its feed is one of `SAMPLE_KINDS`, its `exit` is in `GOOD_EXITS`, its `at` is not
later than `now`, and its value is not `None` or `NOT_JSON` and has the shape of its feed.

The function never changes `reads`, reads no clock, file or the environment: time is a value here.
"""

from fell.core.shapes import KIND_COST, SAMPLE_KINDS, parse_time, shape_problems
from fell.core.source import GOOD_EXITS

POLL_SECONDS = 180
STALE_SECONDS = 3 * POLL_SECONDS
COST_POLL_SECONDS = 1800
COST_STALE_SECONDS = 3 * COST_POLL_SECONDS

# A value that is not None and not any parsed JSON: a read that printed text that did not parse.
NOT_JSON = ()


def _usable(feed, read):
    """True when the read is a usable read of the feed: its exit is 0 or 3, and its value is neither
    `None` nor `NOT_JSON` and has the shape of the feed. The shape is checked before anything else is
    read from the value. `at` is judged by the caller, which knows `now`."""
    if feed not in SAMPLE_KINDS:
        return False
    if read[2] not in GOOD_EXITS:
        return False
    value = read[3]
    if value is None or value is NOT_JSON:
        return False
    return shape_problems(feed, value) == []


def _problem(feed, read):
    """One line on why the newest attempt is not usable, in the order: exit, no output, not JSON,
    not a read feed, the first shape problem, then dated after now."""
    if read[2] not in GOOD_EXITS:
        return f"exit {read[2]}"
    value = read[3]
    if value is None:
        return "no output"
    if value is NOT_JSON:
        return "not JSON"
    if feed not in SAMPLE_KINDS:
        return "not a read feed"
    problems = shape_problems(feed, value)
    if problems:
        return problems[0]
    return "dated after now"


def _row(reads, feed, now):
    """One row for one feed, from every read of it whose `at` is a TIME."""
    attempt = None
    attempt_at = None
    attempt_usable = False
    good = None
    good_at = None
    for read in reads:
        if read[0] != feed:
            continue
        seconds = parse_time(read[1])
        if seconds is None:
            continue
        usable = seconds <= now and _usable(feed, read)
        if attempt is None or seconds >= attempt_at:
            attempt, attempt_at, attempt_usable = read, seconds, usable
        if usable and (good is None or seconds >= good_at):
            good, good_at = read, seconds
    if attempt is None:
        state = "none"
    elif not attempt_usable:
        state = "failed"
    elif now - attempt_at <= (COST_STALE_SECONDS if feed == KIND_COST else STALE_SECONDS):
        state = "fresh"
    else:
        state = "stale"
    return {
        "state": state,
        "good": good,
        "attempt": attempt,
        "good_age": now - good_at if good is not None else None,
        "not_read": list(good[3]["not_read"]) if good is not None else [],
        "problem": None if state != "failed" else _problem(feed, attempt),
    }


def current_picture(reads, now, feeds):
    """{feed: row} with one entry for each name in `feeds`, in that order; a row is the dict `_row`
    builds. Reads of a feed not in `feeds` are ignored; `reads` is never changed."""
    return {feed: _row(reads, feed, now) for feed in feeds}


def remember(kept, fresh, now):
    """Reads to carry forward: from `kept + fresh`, for each name in `SAMPLE_KINDS` order, the
    newest usable read of `current_picture`, and after it the newest attempt when it exists and is
    a different tuple. At most two reads per feed; a feed with no read contributes
    none, and a read of another feed name or with a bad time is dropped. Neither list is changed."""
    picture = current_picture(kept + fresh, now, SAMPLE_KINDS)
    remembered = []
    for feed in SAMPLE_KINDS:
        row = picture[feed]
        good = row["good"]
        if good is not None:
            remembered.append(good)
        attempt = row["attempt"]
        if attempt is not None and attempt != good:
            remembered.append(attempt)
    return remembered
