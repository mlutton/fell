"""Decisions about the answer log, from the caller's settings, bytes, cookie and clock."""

from fell.core.screens import age_text, ticket_url, time_text
from fell.core.shapes import DIGITS, parse_time
from fell.core.source import SOURCE_SAMPLE, sample_folder

LOG_NAME = "answers.log"
MAX_LINES = 10000
MALFORMED_CHARACTERS = 300
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def log_folder(env, source):
    """The sample folder or the same absolute state folder the answer command uses."""
    if source == SOURCE_SAMPLE:
        return sample_folder(env)
    for key, suffix in (("FELL_STATE_DIR", ""), ("XDG_STATE_HOME", "fell"), ("HOME", ".local/state/fell")):
        value = env.get(key)
        if isinstance(value, str) and value.startswith("/") and "\x00" not in value:
            if not suffix:
                return value
            separator = "" if value.endswith("/") else "/"
            return value + separator + suffix
    return None


def _ascii_digits(text):
    return bool(text) and all(char in DIGITS for char in text)


def _good_row(fields):
    if len(fields) != 4:
        return None
    at, number, url, via = fields
    if parse_time(at) is None or not (1 <= len(number) <= 9 and _ascii_digits(number) and number[0] != "0"):
        return None
    issue, _, comment = url.partition("#issuecomment-")
    repo = "/".join(issue.split("/", 6)[3:5])
    if ticket_url(number, repo) != issue or not _ascii_digits(comment):
        return None
    if via not in ("via: fell", "via: command line"):
        return None
    return {"time": at, "number": number, "ticket_url": issue, "comment_url": url, "via": via[5:]}


def _row(line, ended):
    # A replacement character cannot occur in any field of a good row.
    text = line.decode("utf-8", "replace")
    if ended:
        row = _good_row(text.split("\t", 4))
        if row is not None:
            return row
    shown = (" " if char == "\t" else char if char.isprintable() else "�" for char in text[:MALFORMED_CHARACTERS])
    return {"text": "".join(shown)}


def answer_rows(data):
    """(rows, problem) in reverse file order. Only LF separates rows, even an empty one."""
    lines = data.split(b"\n", MAX_LINES + 1)
    last = lines.pop()
    if len(lines) + bool(last) > MAX_LINES:
        return [], f"The answer log exceeds {MAX_LINES} lines."
    rows = [_row(line, ended=True) for line in lines]
    if last:
        rows.append(_row(last, ended=False))
    return rows[::-1], None


def new_lines(total, seen):
    """New lines from the browser's last count, treating an unusable count as absent."""
    if seen is not None and 1 <= len(seen) <= 9 and _ascii_digits(seen):
        count = int(seen)
        if count <= total:
            return total - count
    return total


def _shown_time(at, read_at):
    """`5 Mar, 11:05` for a TIME string, or `5 Mar 2030, 11:05` when the read was in another year."""
    year = "" if at[:4] == read_at[:4] else f" {at[:4]}"
    return f"{int(at[8:10])} {MONTHS[int(at[5:7]) - 1]}{year}, {at[11:16]}"


def answer_log_view(outcome, seen, now):
    """A page and its Now notice, with a total only when the log was available. The log is read for each
    request, so `attempt_at` is the present time whether or not the read was good."""
    attempt_at = time_text(now)
    state, value = outcome
    if state == "missing":
        rows, problem = [], None
    elif state == "read":
        rows, problem = answer_rows(value)
    elif state == "failed":
        rows, problem = [], value or "No reason was supplied."
    else:
        rows, problem = [], "The answer log reader returned an unknown outcome."
    if problem is not None:
        return {"rows": [], "total": None, "problem": problem, "attempt_at": attempt_at,
                "notice": "The answer log could not be read"}
    rows = [dict(row, shown_time=_shown_time(row["time"], attempt_at)) if "time" in row else row for row in rows]
    total = len(rows)
    count = new_lines(total, seen)
    lines = "1 new line" if count == 1 else f"{count or 'No'} new lines"
    return {
        "rows": rows, "total": total, "problem": None,
        "attempt_at": attempt_at, "read_at": attempt_at, "read_age": age_text(0),
        "notice": f"{lines} in the answer log since you last looked",
    }
