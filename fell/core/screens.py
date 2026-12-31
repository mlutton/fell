"""The screens of Fell: what the reads say, as pure decisions on values.

`age_text` and `time_text` turn whole seconds since 1970 into text, and `wait_text` a wait, in days once
it is long; `shown_time` shortens a TIME string; `checkout_line` is one line on a local checkout against
origin/main; `now_view` turns the `work-status-both` row of `fell.core.picture` into what one screen
shows at a time; `work_view` joins that row with the `plan-view` row and the plan's lanes. Every function
takes its time as a value (whole seconds, or the TIME strings the data carries); nothing here reads a
clock, a file, the environment or a process. Strings that come from the data are carried as given, never
changed or followed.
"""

from fell.core.shapes import parse_time

# The sections whose number is a pull request's number, not a ticket's.
PR_SECTIONS = ("merge a pull request", "pull request, not checked")

# The plan ticket states that mean work is moving, and the one that means it is blocked.
MOVING_STATES = ("building", "shaping", "review")

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# A wait is said in days from two of them on.
DAY_SECONDS = 86400
DAYS_FROM = 2 * DAY_SECONDS

# The characters a repository name part may hold: letters, digits, `.`, `_`, `-`.
REPO_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-"


def age_text(seconds):
    """`under 1 min` below 60, `<m> min` below 3600, else `<h> h` (and `<m> min` when they are not
    0). Hours never roll into days: 180000 is `50 h`."""
    if seconds < 60:
        return "under 1 min"
    if seconds < 3600:
        return f"{seconds // 60} min"
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    if minutes == 0:
        return f"{hours} h"
    return f"{hours} h {minutes} min"


def time_text(seconds):
    """The TIME string `YYYY-MM-DDTHH:MM:SSZ` for whole seconds since 1970-01-01T00:00:00Z, the
    inverse of `parse_time`, by whole-number `//` and `%` only."""
    days = seconds // 86400
    rest = seconds % 86400
    z = days + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    year = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    day = doy - (153 * mp + 2) // 5 + 1
    month = mp + 3 if mp < 10 else mp - 9
    year = year + 1 if month <= 2 else year
    return f"{year:04d}-{month:02d}-{day:02d}T{rest // 3600:02d}:{rest % 3600 // 60:02d}:{rest % 60:02d}Z"


def wait_text(seconds):
    """`<d> days`, whole days only, from 48 hours on; `age_text` below that."""
    if seconds >= DAYS_FROM:
        return f"{seconds // DAY_SECONDS} days"
    return age_text(seconds)


def shown_time(at, read_at):
    """`5 Mar, 11:05` for a TIME string, or `5 Mar 2030, 11:05` when the read was in another year."""
    year = "" if at[:4] == read_at[:4] else f" {at[:4]}"
    return f"{int(at[8:10])} {MONTHS[int(at[5:7]) - 1]}{year}, {at[11:16]}"


def _is_commit(commit):
    """True for a string of 7 to 40 lower-case hex digits; anything else is not read."""
    if not isinstance(commit, str) or len(commit) < 7 or len(commit) > 40:
        return False
    return all(c in "0123456789abcdef" for c in commit)


def _is_behind(behind):
    """True for a whole number of commits from 0 up; a `bool`, a negative or another kind is not known."""
    if not isinstance(behind, int) or isinstance(behind, bool):
        return False
    return behind >= 0


def checkout_line(commit, behind):
    """One line on the local checkout: where it is, and how far from origin/main as last fetched.
    A `commit` that is not 7 to 40 lower-case hex digits, and a `behind` that is a `bool`, negative
    or not an int, are treated as not read."""
    if not _is_commit(commit):
        return "Home checkout not read"
    if not _is_behind(behind):
        return f"Home checkout at {commit}, origin/main not known"
    if behind == 0:
        return f"Home checkout at {commit}, level with origin/main as last fetched"
    return f"Home checkout at {commit}, {behind} behind origin/main as last fetched"


def _repo_ok(repo):
    """True for exactly two names joined by one `/`, each non-empty, only REPO_CHARS, and not made
    of dots alone."""
    if not isinstance(repo, str):
        return False
    names = repo.split("/")
    if len(names) != 2:
        return False
    for name in names:
        if name == "" or name.strip(".") == "" or any(c not in REPO_CHARS for c in name):
            return False
    return True


def ticket_url(ticket_number, repo):
    """The issue URL of a ticket number in a repository, or None when the repository is not exactly
    two plain names joined by one `/`."""
    if ticket_number is None or not _repo_ok(repo):
        return None
    return f"https://github.com/{repo}/issues/{ticket_number}"


def _pr_row(pr):
    """One pull request as a screen shows it: `url` only when the data gave a string."""
    url = pr.get("url")
    return {
        "number": pr["number"], "state": pr["state"], "repository": pr["repository"],
        "url": url if isinstance(url, str) else None,
    }


def _prs_of(launches, ticket):
    """Every pull request of every launch of a ticket, in launch order, once per
    `(repository, number)`: the first seen is kept."""
    prs = []
    seen = set()
    for launch in launches:
        if launch["ticket"] != ticket:
            continue
        for pr in launch["prs"]:
            key = (pr["repository"], pr["number"])
            if key in seen:
                continue
            seen.add(key)
            prs.append(_pr_row(pr))
    return prs


def _pr_match(launches, number, repo):
    """(ticket, pr) of the first launch that has a pull request of this number in this repository,
    or None."""
    for launch in launches:
        for pr in launch["prs"]:
            if pr["number"] == number and pr["repository"] == repo:
                return launch["ticket"], pr
    return None


def _items(value, needs, now):
    """The screen's items for `needs`, rows of a good work value: the ones that have a number, the
    ones with a `since` first by `since` ascending and ties by number, then the rest by number. The
    wait bars are scaled to the longest wait among these rows."""
    with_since = [need for need in needs if need["number"] is not None and need["since"] is not None]
    without_since = [need for need in needs if need["number"] is not None and need["since"] is None]
    ordered = sorted(with_since, key=lambda need: (parse_time(need["since"]), need["number"]))
    ordered += sorted(without_since, key=lambda need: need["number"])
    launches = value["launches"]
    repo = value["repo"]
    items = []
    for need in ordered:
        number = need["number"]
        is_pr = need["section"] in PR_SECTIONS
        since = need["since"]
        wait = None if since is None else now - parse_time(since)
        if wait is not None and wait < 0:
            wait = 0
        if is_pr:
            match = _pr_match(launches, number, repo)
            ticket_number = match[0] if match is not None else None
            prs = [_pr_row(match[1])] if match is not None else []
        else:
            ticket_number = number
            prs = _prs_of(launches, number)
        items.append({
            "kind": need["section"], "number": number, "title": need["title"], "labels": need["labels"],
            "lines": need["lines"], "since": since, "wait_seconds": wait,
            "wait_text": wait_text(wait) if wait is not None else None,
            "number_label": f"PR {number}" if is_pr else str(number),
            "wait_percent": None,
            "ticket_number": ticket_number, "ticket_url": ticket_url(ticket_number, repo), "prs": prs,
        })
    waits = [item["wait_seconds"] for item in items if item["wait_seconds"] is not None]
    if waits:
        longest = sorted(waits)[-1]
        for item in items:
            wait = item["wait_seconds"]
            if wait is not None:
                item["wait_percent"] = 0 if longest == 0 else (200 * wait + longest) // (2 * longest)
    return items


def now_view(row, now):
    """What one screen shows from the `work-status-both` row of `fell.core.picture` at `now`: the
    mode (`unread`, `empty` or `items`), the tense, and the items, others, notes and `not_listed`
    of the good read. `items` and `count` hold the numbered rows that wait on the owner: those whose
    `for_owner` is true or absent. `others` holds the numbered rows with `for_owner` false, built and
    ordered the same way. The mode is `empty` when `items` is. With no good read the mode is
    `unread` and the lists are empty."""
    good = row["good"]
    value = good[3] if good is not None else None
    if value is None:
        return {
            "mode": "unread",
            "tense": "present" if row["state"] == "fresh" else "past",
            "all_clear": False,
            "read_at": None,
            "attempt_at": row["attempt"][1] if row["attempt"] is not None else None,
            "read_age": None,
            "read_state": row["state"],
            "problem": row["problem"],
            "not_read": row["not_read"],
            "count": 0,
            "items": [],
            "others": [],
            "notes": [],
            "not_listed": None,
        }
    numbered = [need for need in value["needs"] if need["number"] is not None]
    counted = [need for need in numbered if need.get("for_owner") is not False]
    others = [need for need in numbered if need.get("for_owner") is False]
    mode = "empty" if not counted else "items"
    return {
        "mode": mode,
        "tense": "present" if row["state"] == "fresh" else "past",
        "all_clear": mode == "empty" and row["state"] == "fresh" and row["not_read"] == [],
        "read_at": good[1],
        "attempt_at": row["attempt"][1] if row["attempt"] is not None else None,
        "read_age": age_text(row["good_age"]) if row["good_age"] is not None else None,
        "read_state": row["state"],
        "problem": row["problem"],
        "not_read": row["not_read"],
        "count": len(counted),
        "items": _items(value, counted, now),
        "others": _items(value, others, now),
        "notes": [
            {"kind": need["section"], "lines": need["lines"]}
            for need in value["needs"] if need["number"] is None
        ],
        "not_listed": value["not_listed"],
    }


def plan_mark(state):
    """The plan mark of a plan ticket state, by the table and nothing else."""
    if state in MOVING_STATES:
        return "moving"
    if state == "blocked":
        return "blocked"
    if state == "done":
        return "done"
    return "none"


def _running_launch(launches, ticket):
    """(launch, start) of the running launch of a ticket with the latest `start`, or (None, None)."""
    chosen = None
    chosen_at = None
    for launch in launches:
        if launch["ticket"] != ticket or launch["state"] != "running":
            continue
        start = parse_time(launch["start"])
        if start is None:
            continue
        if chosen_at is None or start > chosen_at:
            chosen, chosen_at = launch, start
    return chosen, chosen_at


def _session(launch, now):
    """The screen's session of a running launch, its age clipped at 0; None without a launch."""
    if launch is None:
        return None
    age = now - parse_time(launch["start"])
    return {
        "role": launch["role"], "model": launch["model"], "state": "running",
        "age_text": age_text(age if age > 0 else 0),
    }


def _work_row(ticket, title, state_text, plan_mark, waits, session, prs):
    return {
        "ticket": ticket, "title": title, "state_text": state_text, "plan_mark": plan_mark,
        "waits": waits, "session": session, "prs": prs,
    }


def work_view(both_row, plan_row, now):
    """What the work screen shows: the `work-status-both` view joined with the `plan-view` row's
    lanes. A ticket is shown once, in the first goal that lists it; a goal left with no ticket is
    not a lane; a ticket with a running launch that is in no lane row is loose, by the `start` of
    its chosen launch and then its number. With no good work read the mode is `unread`, `running`
    and `sessions` are None, every row's `waits`, `session` and `prs` are empty, `loose` is empty,
    and the lanes still come from the plan."""
    view = now_view(both_row, now)
    good = both_row["good"]
    value = good[3] if good is not None else None
    unread = value is None
    launches = value["launches"] if value is not None else []
    plan_good = plan_row["good"]
    plan_value = plan_good[3] if plan_good is not None else None
    period = plan_value["period"] if plan_value is not None else None
    goals = period["goals"] if period is not None else []

    lanes = []
    shown = set()
    for goal in goals:
        rows = []
        for ticket in goal["tickets"]:
            if ticket["number"] in shown:
                continue
            shown.add(ticket["number"])
            if unread:
                waits, session, prs = [], None, []
            else:
                waits = [
                    {"kind": item["kind"], "wait_text": item["wait_text"]}
                    for item in view["items"] if item["ticket_number"] == ticket["number"]
                ]
                session = _session(_running_launch(launches, ticket["number"])[0], now)
                prs = _prs_of(launches, ticket["number"])
            rows.append(_work_row(ticket["number"], ticket["title"], ticket["state_text"], plan_mark(ticket["state"]), waits, session, prs))
        if rows:
            lanes.append({
                "title": goal["title"], "status": goal["status"], "done": goal["done"],
                "counted": goal["counted"], "rows": rows,
            })

    loose = []
    if not unread:
        running = []
        seen = set()
        for launch in launches:
            ticket = launch["ticket"]
            if ticket in shown or ticket in seen or launch["state"] != "running":
                continue
            seen.add(ticket)
            chosen, chosen_at = _running_launch(launches, ticket)
            running.append((chosen_at, ticket, chosen))
        for chosen_at, ticket, chosen in sorted(running, key=lambda item: (item[0], item[1])):
            loose.append(_work_row(
                ticket, None, None, None,
                [
                    {"kind": item["kind"], "wait_text": item["wait_text"]}
                    for item in view["items"] if item["ticket_number"] == ticket
                ],
                _session(chosen, now), _prs_of(launches, ticket),
            ))

    return {
        "mode": "unread" if unread else "shown",
        "read_at": view["read_at"],
        "attempt_at": view["attempt_at"],
        "read_age": view["read_age"],
        "read_state": view["read_state"],
        "problem": view["problem"],
        "not_read": view["not_read"],
        "plan_state": plan_row["state"],
        "plan_read_at": plan_good[1] if plan_good is not None else None,
        "plan_attempt_at": plan_row["attempt"][1] if plan_row["attempt"] is not None else None,
        "plan_read_age": age_text(plan_row["good_age"]) if plan_row["good_age"] is not None else None,
        "plan_problem": plan_row["problem"],
        "tense": "present" if both_row["state"] == "fresh" else "past",
        "running": value["running"] if value is not None else None,
        "sessions": sum(1 for launch in launches if launch["state"] == "running") if value is not None else None,
        "lanes": lanes,
        "loose": loose,
        "shown_tickets": shown | {row["ticket"] for row in loose},
        "tickets_open": sum(len(lane["rows"]) for lane in lanes),
    }
