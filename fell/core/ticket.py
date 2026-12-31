"""Read and join decisions for one Ticket page, using time and reads supplied by the shell."""

from fell.core.access import safe_url
from fell.core.picture import NOT_JSON, STALE_SECONDS
from fell.core.screens import PR_SECTIONS, age_text, plan_mark, ticket_url, time_text, wait_text
from fell.core.shapes import DIGITS, KIND_TICKET, parse_time, shape_problems
from fell.core.source import GOOD_EXITS

UNREAD = "unread"
# The work read lists the ticket only in rows that do not wait on the owner.
NOT_WAITING = "not waiting"
KEPT_TICKETS = 50


def ticket_number(text):
    """An integer from a string of one to six ASCII digits with no leading zero, or None."""
    if not isinstance(text, str) or not 1 <= len(text) <= 6:
        return None
    if text[0] == "0" or any(char not in DIGITS for char in text):
        return None
    return int(text)


def ticket_read_allowed(fetch_site):
    """Whether the request's Sec-Fetch-Site values allow a ticket read."""
    return fetch_site in ((), ("same-origin",), ("none",))


def _plan_state(section, state_text, state):
    return {"section": section, "state_text": state_text, "mark": plan_mark(state)}


def _matching_states(number, section, tickets):
    return [
        _plan_state(section, ticket["state_text"], ticket["state"])
        for ticket in tickets if ticket["number"] == number
    ]


def _block_state(number, block):
    matches = _matching_states(number, block["title"], block["tickets"])
    if not matches and block["next"] is not None:
        matches = _matching_states(number, block["title"], [block["next"]])
    return matches[:1]


def _plan_states(number, plan):
    rows = []
    period = plan["period"]
    if period is not None:
        for block in period["goals"] + period["next"]:
            rows.extend(_block_state(number, block))
        for group in period["closed"]["by_component"]:
            if number in group["tickets"]:
                rows.append(_plan_state(group["component"], "closed", "done"))
    for component in plan["components"]:
        for feature in component["features"]:
            rows.extend(_block_state(number, feature))
        matches = _matching_states(number, component["name"], component["in_no_feature"]["tickets"])
        rows.extend(matches[:1])
    return rows


def ticket_joins(number, plan_feed, work_feed, now_view):
    """Plan sections and direct work needs for a ticket, in screen order.

    UNREAD means the feed has no usable read. None means the usable read has no matching row.
    For the waits, NOT_WAITING means Now's `others` has a row of the ticket and its `items` has
    none, pull request rows included.
    Work wait ordering and ages come from Now; PR needs carry a PR number.
    """
    plan = UNREAD
    if plan_feed["good"] is not None:
        plan = _plan_states(number, plan_feed["good"][3]) or None
    waits = UNREAD
    if work_feed["good"] is not None:
        waits = [
            {"kind": item["kind"], "wait_text": item["wait_text"]}
            for item in now_view["items"]
            if item["ticket_number"] == number and item["kind"] not in PR_SECTIONS
        ] or None
        counted = any(item["ticket_number"] == number for item in now_view["items"])
        if not counted and any(item["ticket_number"] == number for item in now_view.get("others", [])):
            waits = NOT_WAITING
    return plan, waits


def _has_surrogate(value):
    """JSON escape sequences can decode to lone surrogates, which HTML cannot encode as UTF-8."""
    if isinstance(value, str):
        return any("\ud800" <= char <= "\udfff" for char in value)
    if isinstance(value, list):
        return any(_has_surrogate(item) for item in value)
    if isinstance(value, dict):
        return any(_has_surrogate(item) for item in value.values())
    return False


def ticket_read_problem(read, number, now):
    """Why this read cannot be shown, or None when the page can use it."""
    if read is None:
        return "opened from another site"
    exit_code, value = read
    if exit_code not in GOOD_EXITS:
        return f"exit {exit_code}"
    if value is None:
        return "no output"
    if value is NOT_JSON:
        return "not JSON"
    problems = shape_problems(KIND_TICKET, value)
    if problems:
        return "text is not valid Unicode" if _has_surrogate(problems[0]) else problems[0]
    if number is not None and value["number"] != number:
        return "read names a different ticket"
    if parse_time(value["read_at"]) > now:
        return "dated after now"
    if _has_surrogate(value):
        return "text is not valid Unicode"
    if exit_code == 3 and not value["not_read"]:
        return "exit 3 with nothing listed as not read"
    return None


def _question_view(question, now):
    if question is None:
        return None
    if question["answered"]:
        return {"answered": True, "answer_url": question["answer_url"]}
    return {**question, "age": wait_text(now - parse_time(question["created"]))}


def _join_words(rows, label):
    if rows == UNREAD:
        return f"{label} not read"
    if rows is None:
        return f"not in the {label} read"
    if rows == NOT_WAITING:
        return "listed on Now, not waiting on you"
    return None


def ticket_view(read, last_good, plan_row, need_row, now, *, number=None):
    """The page for a read attempt at `now`, with the cached good read if the attempt fails.

    `number` is the requested number when there is one. The joined rows are lists, UNREAD or
    None, and the work rows may be NOT_WAITING. A `read` of None means the request was refused. `good_read` is the (read_at, value)
    of a successful attempt, for the shell to keep.
    """
    problem = ticket_read_problem(read, number, now)
    if last_good is not None and parse_time(last_good[0]) > now:
        last_good = None
    good_read = (read[1]["read_at"], read[1]) if problem is None else None
    shown = good_read or last_good
    at, value = shown if shown is not None else (None, None)
    age = now - parse_time(at) if at is not None else None
    state = "failed"
    if good_read is not None:
        state = "stale" if age > STALE_SECONDS else "fresh"
    ticket = value["ticket"] if value is not None else None
    github = None
    if ticket is not None and safe_url(ticket["url"]):
        github = ticket_url(value["number"], value["repo"])
    plan_words = _join_words(plan_row, "plan")
    work_words = _join_words(need_row, "work")
    return {
        "read_state": state, "read_at": at, "read_age": age_text(age) if age is not None else None,
        "attempt_at": time_text(now), "problem": problem, "good_read": good_read,
        "read_refused": read is None,
        "not_read": value["not_read"] if value is not None else [],
        "repo": value["repo"] if value is not None else None,
        "number": value["number"] if value is not None else number,
        "ticket": ticket, "ticket_url": github,
        "question": _question_view(value["question"], now) if value is not None else None,
        "scope": value["scope"] if value is not None else None,
        "newest": value["newest"] if value is not None else None,
        "plan_words": plan_words, "plan": plan_row if plan_words is None else [],
        "work_words": work_words, "waits": need_row if work_words is None else [],
    }


def remember_ticket(kept, number, good_read):
    """Keep at most fifty distinct successful ticket reads, evicting in first-read order."""
    if good_read is None:
        return kept
    updated = dict(kept)
    earlier = kept.get(number)
    if earlier is None or earlier[0] <= good_read[0]:
        updated[number] = good_read
    return dict(list(updated.items())[-KEPT_TICKETS:])
