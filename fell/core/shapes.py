"""The shapes of the sample files, as one pure check: values in, problems out.

A shape is a nested tuple, written once below and read by `_check`. `shape_problems(kind, value)`
returns one line per problem, each starting with the path of the value (`needs[0].since`) and
saying the kind wanted and the kind found. An empty list means the value has the shape.

The feed kinds are `work-status-both`, `work-status-spend`, `work-status-cost`, `plan-view`,
`ticket-view` (a single ticket read) and `reads` (the manifest of polled attempts).

The rules, one answer per input class:

- a key the shape lists and the value lacks is a problem, except a key the shape marks `may`
  (only a need's `for_owner`), which may be absent and is checked when present; so is a key the
  value has and the shape does not list;
- a `bool` is not an `int`, a `float` is not an `int`, a list is not an object, `null` is allowed
  only where the shape says `opt`;
- a TIME is exactly `YYYY-MM-DDTHH:MM:SSZ`, a real calendar date and a real time of day, UTC; a
  DATE is exactly `YYYY-MM-DD`, a real date;
- `version` is the integer 1;
- a string for `section`, `state` or `status` is not looked at: a new one passes.

Time is a value here: `parse_time` turns a TIME into whole seconds since 1970-01-01T00:00:00Z.
Nothing in this module reads a clock.
"""

DIGITS = "0123456789"

# The kinds of a sample file, in the order the command checks them.
KIND_BOTH = "work-status-both"
KIND_SPEND = "work-status-spend"
KIND_COST = "work-status-cost"
KIND_PLAN = "plan-view"
KIND_READS = "reads"
KIND_TICKET = "ticket-view"
SAMPLE_KINDS = (KIND_BOTH, KIND_SPEND, KIND_PLAN, KIND_COST)
FEEDS = SAMPLE_KINDS
FILE_OF_KIND = {
    KIND_BOTH: "work-status-both.json",
    KIND_SPEND: "work-status-spend.json",
    KIND_COST: "work-status-cost.json",
    KIND_PLAN: "plan-view.json",
    KIND_READS: "reads.json",
}


def _all_digits(text):
    """True for a non-empty string of ASCII digits only (`isdigit` also takes other scripts)."""
    return text != "" and all(c in DIGITS for c in text)


def _is_leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_in_month(year, month):
    if month == 2:
        return 29 if _is_leap(year) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def parse_date(text):
    """(year, month, day) for exactly `YYYY-MM-DD` naming a real date, else None."""
    if not isinstance(text, str) or len(text) != 10 or text[4] != "-" or text[7] != "-":
        return None
    year_text, month_text, day_text = text[0:4], text[5:7], text[8:10]
    if not (_all_digits(year_text) and _all_digits(month_text) and _all_digits(day_text)):
        return None
    year, month, day = int(year_text), int(month_text), int(day_text)
    if year < 1 or month < 1 or month > 12 or day < 1 or day > _days_in_month(year, month):
        return None
    return (year, month, day)


def _days_from_civil(year, month, day):
    """Days since 1970-01-01 of a real date (the proleptic Gregorian calendar)."""
    year = year - 1 if month <= 2 else year
    era = year // 400
    year_of_era = year - era * 400
    day_of_year = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    day_of_era = year_of_era * 365 + year_of_era // 4 - year_of_era // 100 + day_of_year
    return era * 146097 + day_of_era - 719468


def parse_time(text):
    """Whole seconds since 1970-01-01T00:00:00Z for exactly `YYYY-MM-DDTHH:MM:SSZ`, else None.

    A real calendar date and a real time of day (hour 0 to 23, minute and second 0 to 59), UTC
    only: an offset, a lower-case `t` or `z`, a missing part or a leap second is None.
    """
    if not isinstance(text, str) or len(text) != 20 or text[10] != "T" or text[13] != ":" or text[16] != ":" or text[19] != "Z":
        return None
    date = parse_date(text[0:10])
    hour_text, minute_text, second_text = text[11:13], text[14:16], text[17:19]
    if date is None or not (_all_digits(hour_text) and _all_digits(minute_text) and _all_digits(second_text)):
        return None
    hour, minute, second = int(hour_text), int(minute_text), int(second_text)
    if hour > 23 or minute > 59 or second > 59:
        return None
    return _days_from_civil(date[0], date[1], date[2]) * 86400 + hour * 3600 + minute * 60 + second


def plain_file_name(name):
    """True for a bare file name a manifest may list: ASCII letters, digits, `-`, `_`, `.`, ending `.json`.

    No folder part, no leading dot, no `..`: a name that passes cannot leave the sample folder.
    """
    if not isinstance(name, str) or not name.endswith(".json") or name.startswith(".") or ".." in name:
        return False
    return all(c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_." for c in name)


# --- the shapes ---------------------------------------------------------------------------

STR = ("str",)
INT = ("int",)
BOOL = ("bool",)
TIME = ("time",)
DATE = ("date",)
ANY_OBJECT = ("map",)
ANY_LIST = ("array",)
VERSION = ("const", 1)


def _opt(spec):
    return ("opt", spec)


def _may(spec):
    """A key an object may lack. Present, its value is checked against `spec`, `null` included."""
    return ("may", spec)


def _list_of(spec):
    return ("list", spec)


def _obj(fields):
    return ("obj", fields)


TICKET = _obj({
    "number": INT, "title": STR, "state": STR, "state_text": STR, "blocked_by": _list_of(STR),
})

BLOCK_FIELDS = {
    "title": STR, "status": STR, "done": INT, "counted": INT, "more": BOOL, "empty": INT,
    "next": _opt(TICKET), "tickets": _list_of(TICKET),
}
BLOCK = _obj(BLOCK_FIELDS)
FEATURE = _obj({
    **BLOCK_FIELDS,
    "id": STR, "added": DATE, "stale": BOOL, "discussed": _list_of(STR), "record": _opt(STR), "deferred": _list_of(STR),
})

NEED = _obj({
    "section": STR, "number": _opt(INT), "title": STR, "labels": _list_of(STR), "lines": _list_of(STR),
    "since": _opt(TIME), "for_owner": _may(BOOL),
})
PULL = _obj({
    "number": INT, "state": _opt(STR), "draft": _opt(BOOL), "opened": _opt(TIME), "ended": _opt(TIME),
    "url": STR, "repository": STR,
})
TICKET_RELATION = _obj({"number": INT, "title": STR, "state": STR, "repository": STR, "url": STR})
COMMENT_TEXT = {"url": STR, "created": TIME, "body": STR}
LAUNCH = _obj({
    "ticket": INT, "closed": BOOL, "role": STR, "model": STR, "state": STR, "start": TIME, "end": _opt(TIME),
    "minutes": INT, "to_pr_minutes": _opt(INT), "in_pr_minutes": _opt(INT), "prs": _list_of(PULL),
})

READ_HEAD = {"version": VERSION, "repo": STR, "read_at": TIME}

TICKET_VIEW = _obj({
    **READ_HEAD,
    "not_read": _list_of(STR), "number": INT,
    "ticket": _obj({
        "title": STR, "state": STR, "labels": _list_of(STR), "url": STR,
        "blocked_by": _list_of(TICKET_RELATION), "blocks": _list_of(TICKET_RELATION),
        "pulls": _list_of(PULL),
    }),
    "scope": _opt(_obj({**COMMENT_TEXT, "heading": STR, "author": STR})),
    "newest": _opt(_obj({**COMMENT_TEXT, "heading": _opt(STR), "author": STR})),
    "question": _opt(_obj({**COMMENT_TEXT, "heading": STR, "answered": BOOL, "answer_url": _opt(STR)})),
})

WORK_STATUS_BOTH = _obj({
    **READ_HEAD,
    "days": INT, "not_read": _list_of(STR), "needs": _list_of(NEED), "not_listed": STR,
    "running": _obj({"claude": INT, "codex": INT, "unknown": INT}),
    "launches": _list_of(LAUNCH),
})

# The spend object is checked to its nineteen keys and their kinds only.
SPEND_FIELDS = {
    "weights": ANY_OBJECT, "quota": ANY_OBJECT, "unmatched": ANY_OBJECT,
    "rows": ANY_LIST, "tickets": ANY_LIST, "reviews": ANY_LIST, "pulls": ANY_LIST, "entries": ANY_LIST,
    "codex": ANY_LIST, "unresolved_planners": ANY_LIST, "planners_before_window": ANY_LIST,
    "unknown_models": ANY_LIST,
    "unusable_quota_lines": INT, "without_entry": INT, "bad_records": INT, "skipped_lines": INT,
    "skipped_links": INT, "unopened_files": INT,
    "not_counted": STR,
}
WORK_STATUS_SPEND = _obj({
    **READ_HEAD, "days": INT, "not_read": _list_of(STR), "spend": _obj(SPEND_FIELDS),
})

COUNTED_PARTS = ("shaping", "checks", "building", "review", "planning share")
COST_REASONS = (
    "no session file", "codex session", "codex build", "local build", "dispatched build",
    "architect run", "planner session not found", "unknown model",
)
COST_COUNTS = ("input", "cache_write_5m", "cache_write_1h", "cache_read", "output")
WORK_STATUS_COST = _obj({
    **READ_HEAD, "days": INT, "not_read": _list_of(STR),
    "cost": _list_of(_obj({
        "ticket": INT, "title": STR, "closed": BOOL, "total_weighted": _opt(INT),
        "parts": _list_of(_obj({
            "part": ("oneof", COUNTED_PARTS), "weighted": _opt(INT),
            **{kind: INT for kind in COST_COUNTS},
        })),
        "not_counted": _list_of(_obj({
            "part": ("oneof", COUNTED_PARTS + ("architect",)), "why": ("oneof", COST_REASONS),
        })),
        "codex": _list_of(_obj({
            "role": STR, "model": STR, "effort": STR, "input": INT, "cached": INT, "output": INT,
        })),
    })),
    "reads": _obj({"files": INT, "opened": INT, "cache": ("oneof", ("off", "reused", "rebuilt", "not written"))}),
})

PLAN_VIEW = _obj({
    **READ_HEAD,
    "not_read": _list_of(STR),
    "period": _opt(_obj({
        "start": TIME, "end": TIME,
        "day": _obj({"number": _opt(INT), "of": INT, "ended": BOOL}),
        "goals": _list_of(BLOCK), "next": _list_of(BLOCK),
        "closed": _obj({
            "total": INT,
            "by_component": _list_of(_obj({"component": STR, "tickets": _list_of(INT)})),
        }),
    })),
    "components": _list_of(_obj({
        "name": STR, "slug": STR, "features_done": INT, "features_counted": INT,
        "features": _list_of(FEATURE),
        "in_no_feature": _obj({"tickets": _list_of(TICKET), "blocked_or_outline": INT}),
    })),
})

READS = _obj({
    "version": VERSION, "now": TIME,
    "reads": _list_of(_obj({
        "feed": ("oneof", FEEDS), "at": TIME, "exit": ("oneof", (0, 1, 2, 3)), "file": _opt(STR),
    })),
})

SHAPES = {
    KIND_BOTH: WORK_STATUS_BOTH,
    KIND_SPEND: WORK_STATUS_SPEND,
    KIND_COST: WORK_STATUS_COST,
    KIND_PLAN: PLAN_VIEW,
    KIND_READS: READS,
    KIND_TICKET: TICKET_VIEW,
}


# --- the check ----------------------------------------------------------------------------


def _found(value):
    """The kind of a value, as a word, for a message."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if isinstance(value, list):
        return "list"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def _where(path):
    return path if path != "" else "(top)"


def _key_path(path, key):
    return key if path == "" else f"{path}.{key}"


def _wanted(spec):
    """The kind a spec wants, as a word, for a message."""
    kind = spec[0]
    if kind == "time":
        return "TIME (YYYY-MM-DDTHH:MM:SSZ)"
    if kind == "date":
        return "DATE (YYYY-MM-DD)"
    if kind == "map":
        return "object"
    if kind == "array":
        return "list"
    if kind == "obj":
        return "object"
    if kind == "const":
        return f"the int {spec[1]}"
    if kind == "oneof":
        return "one of " + ", ".join(str(item) for item in spec[1])
    if kind == "opt":
        return _wanted(spec[1]) + " or null"
    return kind


def _check(spec, value, path, problems):
    kind = spec[0]
    if kind == "opt":
        if value is not None:
            _check(spec[1], value, path, problems)
        return
    if kind == "may":
        _check(spec[1], value, path, problems)
    elif kind == "const":
        if _found(value) != "int" or value != spec[1]:
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got {_found(value)} {value!r}")
    elif kind == "oneof":
        if _found(value) != _found(spec[1][0]) or value not in spec[1]:
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got {_found(value)} {value!r}")
    elif kind in ("str", "int", "bool"):
        if _found(value) != kind:
            problems.append(f"{_where(path)}: wanted {kind}, got {_found(value)}")
    elif kind == "time":
        if _found(value) != "str":
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got {_found(value)}")
        elif parse_time(value) is None:
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got the string {value!r}")
    elif kind == "date":
        if _found(value) != "str":
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got {_found(value)}")
        elif parse_date(value) is None:
            problems.append(f"{_where(path)}: wanted {_wanted(spec)}, got the string {value!r}")
    elif kind == "map":
        if _found(value) != "object":
            problems.append(f"{_where(path)}: wanted object, got {_found(value)}")
    elif kind == "array":
        if _found(value) != "list":
            problems.append(f"{_where(path)}: wanted list, got {_found(value)}")
    elif kind == "list":
        if _found(value) != "list":
            problems.append(f"{_where(path)}: wanted list, got {_found(value)}")
        else:
            for index, item in enumerate(value):
                _check(spec[1], item, f"{path}[{index}]", problems)
    elif kind == "obj":
        if _found(value) != "object":
            problems.append(f"{_where(path)}: wanted object, got {_found(value)}")
            return
        for key, sub in spec[1].items():
            if key not in value:
                if sub[0] == "may":
                    continue
                problems.append(f"{_key_path(path, key)}: missing key (wanted {_wanted(sub)})")
            else:
                _check(sub, value[key], _key_path(path, key), problems)
        for key in sorted(k for k in value if k not in spec[1]):
            problems.append(f"{_key_path(path, str(key))}: extra key the shape does not list")
    else:
        problems.append(f"{_where(path)}: shape table has an unknown entry {kind!r}")


def shape_problems(kind, value):
    """One line per way `value` is not a `kind` file; `[]` when it is. An unknown kind is one problem."""
    if not isinstance(kind, str) or kind not in SHAPES:
        return [f"unknown shape kind {kind!r}; known: " + ", ".join(SHAPES)]
    problems = []
    _check(SHAPES[kind], value, "", problems)
    if kind == KIND_COST and not problems:
        seen = set()
        for index, ticket in enumerate(value["cost"]):
            number = ticket["ticket"]
            if number in seen:
                problems.append(f"cost[{index}].ticket: duplicate ticket in the cost read")
            seen.add(number)
    return problems
