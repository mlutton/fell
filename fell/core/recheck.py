"""Rechecking Now: whether a press or a poll has to read, whether a request may start a read, what the
form carried, and which items dropped off. All pure: the times of asking and of the last read's start are
arguments, in seconds of a clock that never goes back, and nothing here reads a clock, a request or a file.
"""

RECHECK_REUSE_SECONDS = 10

PULL_REQUEST_PREFIX = "PR "
NUMBER_DIGITS = 9


def needs_read(started, by_press, asked):
    """True when a caller that asked at `asked` must read. `started` is when the last read started, `None`
    before the first, and `by_press` whether a press started it. A read that started at or after `asked`
    answers the caller, and so does a press's read started no more than `RECHECK_REUSE_SECONDS` before."""
    if started is None:
        return True
    if started >= asked:
        return False
    return not (by_press and asked - started <= RECHECK_REUSE_SECONDS)


def recheck_allowed(origins, fetch_sites, host):
    """Whether a press may start a read: exactly one `Origin`, the same string as `http://` and the `Host`
    as sent, and `Sec-Fetch-Site` absent or exactly `same-origin`. The values of each header are a tuple."""
    if not isinstance(host, str) or host == "":
        return False
    return origins == (f"http://{host}",) and fetch_sites in ((), ("same-origin",))


def _number_of(label):
    """The item's number in `5017` or `PR 5041`, or `None` for any other text."""
    digits = label.removeprefix(PULL_REQUEST_PREFIX)
    if len(digits) > NUMBER_DIGITS or not (digits.isascii() and digits.isdigit()):
        return None
    return int(digits)


def seen_rows(labels, titles):
    """The rows a form says were counted, as `(number, label, title)` in the order sent, or `None` when the
    two lists differ in length or a label is not a number's."""
    if len(labels) != len(titles):
        return None
    rows = []
    for index, label in enumerate(labels):
        number = _number_of(label)
        if number is None:
            return None
        rows.append((number, label, titles[index]))
    return tuple(rows)


def recheck_result(success, view, rows):
    """What a recheck found, from whether the read was kept, the Now view after it and the rows seen before
    it. `kind` is `failed`, `partial`, `dropped` or `nothing`; `at` is the work read's `HH:MM` (`None` when
    failed); `dropped` holds each number that no counted row has now, once, as it was seen."""
    if not success or view["mode"] == "unread" or view["read_state"] != "fresh":
        return {"kind": "failed", "at": None, "dropped": []}
    at = view["read_at"][11:16]
    if view["not_read"]:
        return {"kind": "partial", "at": at, "dropped": []}
    counted = {item["number"] for item in view["items"]}
    listed = {item["number"] for item in view["others"]}
    named = set()
    dropped = []
    for number, label, title in rows:
        if number in counted or number in named:
            continue
        named.add(number)
        dropped.append({"label": label, "title": title, "listed": number in listed})
    return {"kind": "dropped" if dropped else "nothing", "at": at, "dropped": dropped}
