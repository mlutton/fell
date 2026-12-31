"""Checks over the parsed sample files: the shapes, consistency, the manifest of reads, and coverage of the cases.

`sample_problems` runs them all in order; each is pure: values in, a list of problem lines out, `[]`
for none. The shell reads the files and hands the parsed values over; the shapes of single files are
`fell.core.shapes`'s. `parsed` is `{kind: value}` for the kinds `work-status-both`,
`work-status-spend`, `plan-view` and `reads` (the manifest), with optional `tickets` keyed by
ticket number. The functions other than
`sample_problems` assume the shape check passed for what they read. A file the shell did not parse
as JSON is `NOT_JSON` (`fell.core.picture`).

Time is a value: `now` is the manifest's `now`, passed in as whole seconds where a function needs
it; nothing here reads a clock.

The cases (`CASES`) are what the sample must be able to show; `coverage_problems` names each one
that is missing by its id.
"""

from fell.core.answerlog import LOG_NAME
from fell.core.picture import current_picture
from fell.core.shapes import (
    DIGITS, FILE_OF_KIND, KIND_BOTH, KIND_COST, KIND_PLAN, KIND_READS, KIND_TICKET, SAMPLE_KINDS,
    parse_time, plain_file_name, shape_problems,
)
from fell.core.source import GOOD_EXITS
from fell.core.ticket import ticket_number, ticket_read_problem

README_NAME = "README.md"

SECTION_QUESTION = "answer a question"
SECTION_MERGE = "merge a pull request"
SECTION_RELEASE = "release"
SECTION_PROMPT = "session waiting on a tool call"
SECTION_LIMIT = "not read in full"
SECTIONS_WITH_TIME = (SECTION_QUESTION, SECTION_MERGE, SECTION_RELEASE)
SECTIONS_WITHOUT_TIME = (SECTION_PROMPT, SECTION_LIMIT)

LANE_TAGS = ("(lane A)", "(lane B)", "(lane C)")

CASES = (
    "blocker-question", "blocker-merge", "blocker-release", "blocker-prompt", "blocker-blocked",
    "goals-stages", "lanes", "public-pr", "pr-not-read", "limit-line",
    "read-fresh", "read-stale", "read-failed",
    "ticket-open-question", "ticket-scope-with-pull", "ticket-nothing-written",
    "not-for-owner", "cost-not-counted",
)


# --- what the files hold ------------------------------------------------------------------


def _blocks_of_plan(plan):
    """[(where, block)] for every goal, next block and feature of a plan-view value."""
    found = []
    period = plan.get("period")
    if period is not None:
        for index, block in enumerate(period["goals"]):
            found.append((f"period.goals[{index}]", block))
        for index, block in enumerate(period["next"]):
            found.append((f"period.next[{index}]", block))
    for c_index, component in enumerate(plan["components"]):
        for f_index, feature in enumerate(component["features"]):
            found.append((f"components[{c_index}].features[{f_index}]", feature))
    return found


def plan_tickets(plan):
    """[(where, ticket)] for every ticket a plan-view value holds, a block's `next` included."""
    found = []
    for where, block in _blocks_of_plan(plan):
        for index, ticket in enumerate(block["tickets"]):
            found.append((f"{where}.tickets[{index}]", ticket))
        if block["next"] is not None:
            found.append((f"{where}.next", block["next"]))
    for c_index, component in enumerate(plan["components"]):
        for index, ticket in enumerate(component["in_no_feature"]["tickets"]):
            found.append((f"components[{c_index}].in_no_feature.tickets[{index}]", ticket))
    return found


def ticket_file_digits(name):
    """The ASCII digits in a name of the form ticket-<digits>.json, or None."""
    if not name.startswith("ticket-") or not name.endswith(".json"):
        return None
    digits = name[7:-5]
    return digits if digits and all(c in DIGITS for c in digits) else None


def _ticket_file_problems(name, digits, value, plan_rows, question_needs, now):
    problems = []
    number = value["number"]
    if ticket_number(digits) != number:
        problems.append(f"{name}: number: {number} does not match a usable number in the file name")
    read_problem = ticket_read_problem((0, value), number, now)
    if read_problem is not None:
        problems.append(f"{name}: {read_problem}")
    title = value["ticket"]["title"]
    if any(ticket["title"] != title for _, ticket in plan_rows if ticket["number"] == number):
        problems.append(f"{name}: ticket.title: differs from the title in the plan read")
    question = value["question"]
    since = {need["since"] for need in question_needs if need["number"] == number}
    if since and question is None:
        problems.append(f"{name}: question: missing for the question in the work read")
    elif since and since != {question["created"]}:
        problems.append(f"{name}: question.created: differs from since in the work read")
    return problems


def _launches(parsed):
    both = parsed.get(KIND_BOTH)
    return both["launches"] if both is not None else []


def _running_numbers(parsed):
    return {launch["ticket"] for launch in _launches(parsed) if launch["end"] is None}


def _kind_of_model(model):
    """`claude` for a model name starting `claude`, `codex` for one starting `gpt`, else `unknown`."""
    if model.startswith("claude"):
        return "claude"
    if model.startswith("gpt"):
        return "codex"
    return "unknown"


def _sample_numbers(parsed):
    numbers = {launch["ticket"] for launch in _launches(parsed)}
    both = parsed.get(KIND_BOTH)
    if both is not None:
        numbers |= {need["number"] for need in both["needs"] if need["number"] is not None}
    plan = parsed.get(KIND_PLAN)
    if plan is not None:
        numbers |= {ticket["number"] for _, ticket in plan_tickets(plan)}
    return numbers


# --- consistency ---------------------------------------------------------------------------


def consistency_problems(parsed):
    """One line per rule a file or two files break; each line starts with the rule's name.

    - `running`: the `running` counts equal the launch rows with no `end`, by kind of model;
    - `closed-total`: `closed.total` equals the lengths of `by_component[].tickets` added up;
    - `since`: a need's `since` is null for `session waiting on a tool call` and `not read in
      full`, and a TIME for `answer a question`, `merge a pull request` and `release`;
    - `blocked`: a ticket in state `blocked` has blockers and `state_text` equal to `blocked by `
      and its blockers joined with `, `;
    - `building`: a ticket in state `building` has a launch row with no `end`;
    - `blocker-ref`: each `#<n>` in `blocked_by` is a ticket of the sample, and each other entry is
      a full URL (`https://...`).
    """
    problems = []
    both = parsed.get(KIND_BOTH)
    plan = parsed.get(KIND_PLAN)
    if both is not None:
        counts = {"claude": 0, "codex": 0, "unknown": 0}
        for launch in both["launches"]:
            if launch["end"] is None:
                counts[_kind_of_model(launch["model"])] += 1
        for name in ("claude", "codex", "unknown"):
            if both["running"][name] != counts[name]:
                problems.append(
                    f"running: running.{name} is {both['running'][name]} but {counts[name]} launch rows "
                    f"with no end have a {name} model"
                )
        for index, need in enumerate(both["needs"]):
            if need["section"] in SECTIONS_WITH_TIME and need["since"] is None:
                problems.append(f"since: needs[{index}] is in section {need['section']!r} and its since is null")
            if need["section"] in SECTIONS_WITHOUT_TIME and need["since"] is not None:
                problems.append(f"since: needs[{index}] is in section {need['section']!r} and its since is not null")
    if plan is not None:
        period = plan.get("period")
        if period is not None:
            listed = sum(len(item["tickets"]) for item in period["closed"]["by_component"])
            if period["closed"]["total"] != listed:
                problems.append(
                    f"closed-total: period.closed.total is {period['closed']['total']} but by_component lists {listed} tickets"
                )
        running = _running_numbers(parsed)
        known = _sample_numbers(parsed)
        for where, ticket in plan_tickets(plan):
            if ticket["state"] == "blocked":
                expected = "blocked by " + ", ".join(ticket["blocked_by"])
                if not ticket["blocked_by"]:
                    problems.append(f"blocked: {where} is blocked and has no blocked_by")
                elif ticket["state_text"] != expected:
                    problems.append(f"blocked: {where} state_text is {ticket['state_text']!r}, wanted {expected!r}")
            if ticket["state"] == "building" and both is not None and ticket["number"] not in running:
                problems.append(f"building: {where} (ticket {ticket['number']}) is building and no launch row with no end names it")
            for entry in ticket["blocked_by"]:
                problems.extend(_blocker_problems(where, entry, known))
    return problems


def _blocker_problems(where, entry, known):
    if entry.startswith("#"):
        digits = entry[1:]
        if digits == "" or not all(c in "0123456789" for c in digits):
            return [f"blocker-ref: {where} blocked_by entry {entry!r} is not '#<number>' or a full URL"]
        if int(digits) not in known:
            return [f"blocker-ref: {where} blocked_by entry {entry!r} is not a ticket of the sample"]
        return []
    if entry.startswith("https://") and len(entry) > len("https://"):
        return []
    return [f"blocker-ref: {where} blocked_by entry {entry!r} is not '#<number>' or a full URL"]


# --- the manifest --------------------------------------------------------------------------


def manifest_problems(manifest, parsed_files):
    """One line per way the manifest of reads and the folder's files disagree.

    `parsed_files` is `{file name: parsed JSON}` for every file of the folder except `reads.json`;
    a file the shell did not parse as JSON holds `NOT_JSON`. The rules:

    - `now` is a TIME; each read's `at` is a TIME no later than `now`;
    - exit 0 or 3 lists the feed's own file (`FILE_OF_KIND`), which is in the folder, whose
      `read_at` equals `at`; exit 3 needs a non-empty `not_read` in it and exit 0 an empty one;
    - exit 1 or 2 lists no file;
    - a file name is a bare name (no folder part, so it cannot leave the folder);
    - a JSON file of the folder that no read lists is a problem, and so is any file that is not
      JSON other than `README.md` or `answers.log`.
    """
    problems = []
    now = parse_time(manifest.get("now"))
    if now is None:
        problems.append(f"now: {manifest.get('now')!r} is not a TIME (YYYY-MM-DDTHH:MM:SSZ)")
    listed = set()
    for index, read in enumerate(manifest.get("reads", [])):
        where = f"reads[{index}]"
        at = parse_time(read.get("at"))
        if at is None:
            problems.append(f"{where}.at: {read.get('at')!r} is not a TIME (YYYY-MM-DDTHH:MM:SSZ)")
        elif now is not None and at > now:
            problems.append(f"{where}.at: {read['at']} is later than now ({manifest['now']})")
        exit_code, file = read.get("exit"), read.get("file")
        if exit_code in GOOD_EXITS:
            problems.extend(_good_read_problems(where, read, file, parsed_files, listed))
        elif file is not None:
            problems.append(f"{where}.file: exit {exit_code} reads nothing, so file must be null, got {file!r}")
    for name in sorted(parsed_files):
        if ticket_file_digits(name) is not None:
            continue
        if isinstance(parsed_files[name], tuple):
            if name not in (README_NAME, LOG_NAME):
                problems.append(f"{name}: unexpected file in the sample folder (only JSON files, {README_NAME} and {LOG_NAME})")
        elif name not in listed:
            problems.append(f"{name}: a sample file that no read in reads.json lists")
    return problems


def _good_read_problems(where, read, file, parsed_files, listed):
    if not plain_file_name(file):
        return [f"{where}.file: {file!r} is not a bare file name ending .json"]
    if file != FILE_OF_KIND.get(read.get("feed")):
        return [f"{where}.file: {file!r} is not the file of feed {read.get('feed')!r} ({FILE_OF_KIND.get(read.get('feed'))})"]
    listed.add(file)
    if file not in parsed_files or isinstance(parsed_files[file], tuple):
        return [f"{where}.file: {file} is listed and is not in the sample folder"]
    content = parsed_files[file]
    if not isinstance(content, dict):
        return [f"{where}.file: {file} is not a JSON object"]
    problems = []
    if content.get("read_at") != read.get("at"):
        problems.append(f"{where}: read_at of {file} is {content.get('read_at')!r}, not the read's at {read.get('at')!r}")
    not_read = content.get("not_read", [])
    if read["exit"] == 3 and not not_read:
        problems.append(f"{where}: exit 3 means part of it was not read, and {file} has an empty not_read")
    if read["exit"] == 0 and not_read:
        problems.append(f"{where}: exit 0 means all of it was read, and {file} has a non-empty not_read")
    return problems


# --- coverage ------------------------------------------------------------------------------


def _needs(parsed):
    both = parsed.get(KIND_BOTH)
    return both["needs"] if both is not None else []


def _has_section(parsed, section):
    return any(need["section"] == section for need in _needs(parsed))


def _blocked_by_a_sample_ticket(parsed):
    plan = parsed.get(KIND_PLAN)
    if plan is None:
        return False
    known = _sample_numbers(parsed)
    for _, ticket in plan_tickets(plan):
        if ticket["state"] != "blocked":
            continue
        for entry in ticket["blocked_by"]:
            if entry.startswith("#") and entry[1:].isascii() and entry[1:].isdigit():
                other = int(entry[1:])
                if other != ticket["number"] and other in known:
                    return True
    return False


def _goals(parsed):
    plan = parsed.get(KIND_PLAN)
    if plan is None or plan.get("period") is None:
        return []
    return plan["period"]["goals"]


def _goals_have_stages(parsed):
    statuses = {goal["status"] for goal in _goals(parsed)}
    return len(statuses) >= 3 and "done" in statuses and "building" in statuses


def _lanes_run(parsed):
    running = _running_numbers(parsed)
    covered = set()
    for goal in _goals(parsed):
        tags = [tag for tag in LANE_TAGS if tag in goal["title"]]
        if len(tags) == 1 and any(ticket["number"] in running for ticket in goal["tickets"]):
            covered.add(tags[0])
    return len(covered) == len(LANE_TAGS)


def _public_pr(parsed):
    both = parsed.get(KIND_BOTH)
    if both is None:
        return False
    for launch in both["launches"]:
        for pull in launch["prs"]:
            if pull["repository"] != both["repo"] and pull["url"].startswith("https://") and f"/{pull['repository']}/" in pull["url"]:
                return True
    return False


def _pr_not_read(parsed):
    return any(
        pull["state"] is None and pull["draft"] is None and pull["opened"] is None
        for launch in _launches(parsed)
        for pull in launch["prs"]
    )


def _read_states(parsed, now):
    """Which of read-fresh, read-stale, read-failed the manifest shows, as a set of ids.

    The manifest's reads go through `current_picture`, each with the value of the file it lists
    (`None` for a read that lists none): a feed in state `fresh` shows read-fresh, one in state
    `stale` read-stale, and one in state `failed` that has a good read read-failed.
    """
    manifest = parsed.get("reads")
    found = set()
    if manifest is None:
        return found
    reads = [
        (read["feed"], read["at"], read["exit"], parsed.get(read["feed"]) if read["file"] is not None else None)
        for read in manifest["reads"]
    ]
    for row in current_picture(reads, now, SAMPLE_KINDS).values():
        if row["state"] == "fresh":
            found.add("read-fresh")
        if row["state"] == "stale":
            found.add("read-stale")
        if row["state"] == "failed" and row["good"] is not None:
            found.add("read-failed")
    return found


def coverage_problems(parsed, now):
    """One line per case the sample cannot show, each holding the case's id (see `CASES`).

    `now` is whole seconds (the manifest's `now` parsed by the caller). The cases:

    - `blocker-question`, `blocker-merge`, `blocker-release`, `blocker-prompt`: a need in section
      `answer a question`, `merge a pull request`, `release`, `session waiting on a tool call`;
    - `blocker-blocked`: a plan ticket in state `blocked` whose blocker is another ticket of the sample;
    - `goals-stages`: goals with at least three different `status` values, one `done`, one `building`;
    - `lanes`: three goals tagged `(lane A)`, `(lane B)`, `(lane C)`, each holding a ticket a launch
      row shows running;
    - `public-pr`: a launch's pull request whose `repository` is not the sample's `repo` and whose
      `url` is on that repository; `pr-not-read`: one whose `state`, `draft` and `opened` are null;
    - `limit-line`: a need with a null `number` in section `not read in full`;
    - `read-fresh`, `read-stale`, `read-failed`: a feed that `current_picture` gives the state
      `fresh`, `stale` or `failed` (`failed` with a good read) at `now`, from the manifest's reads
      and the files they list;
    - `ticket-open-question`, `ticket-scope-with-pull`, `ticket-nothing-written`: ticket reads
      with an unanswered question, scope and a pull request, or no question, newest comment or scope;
    - `not-for-owner`: a need with a number and `for_owner` false;
    - `cost-not-counted`: a cost ticket with something that could not be counted.
    """
    present = {
        "blocker-question": _has_section(parsed, SECTION_QUESTION),
        "blocker-merge": _has_section(parsed, SECTION_MERGE),
        "blocker-release": _has_section(parsed, SECTION_RELEASE),
        "blocker-prompt": _has_section(parsed, SECTION_PROMPT),
        "blocker-blocked": _blocked_by_a_sample_ticket(parsed),
        "goals-stages": _goals_have_stages(parsed),
        "lanes": _lanes_run(parsed),
        "public-pr": _public_pr(parsed),
        "pr-not-read": _pr_not_read(parsed),
        "limit-line": any(
            need["number"] is None and need["section"] == SECTION_LIMIT for need in _needs(parsed)
        ),
        "not-for-owner": any(
            need["number"] is not None and need.get("for_owner") is False for need in _needs(parsed)
        ),
    }
    read_cases = _read_states(parsed, now)
    for case in ("read-fresh", "read-stale", "read-failed"):
        present[case] = case in read_cases
    cost = parsed.get(KIND_COST)
    present["cost-not-counted"] = cost is not None and any(ticket["not_counted"] for ticket in cost["cost"])
    tickets = parsed.get("tickets", {}).values()
    present["ticket-open-question"] = any(
        value["question"] is not None and not value["question"]["answered"] for value in tickets
    )
    present["ticket-scope-with-pull"] = any(value["scope"] is not None and value["ticket"]["pulls"] for value in tickets)
    present["ticket-nothing-written"] = any(
        value["scope"] is None and value["newest"] is None and value["question"] is None for value in tickets
    )
    return [f"coverage: case {case} is not shown by the sample" for case in CASES if not present[case]]


# --- all of it -----------------------------------------------------------------------------


def sample_problems(manifest, files):
    """(problem lines, number of reads or None) for a sample folder's parsed files.

    `manifest` is the parsed `reads.json`. `files` is `{file name: parsed JSON or NOT_JSON}` for
    every entry of the folder but `reads.json`, as the shell's `load_folder` returns it; the core
    builds `{kind: value}` and its `tickets` mapping from it. First the shape problems of the manifest and each read file,
    each line prefixed `<file name>: `; when there are any, only those come back, with a count of
    `None`. Otherwise the manifest, consistency and coverage lines, in that order, with the number
    of reads in the manifest.
    """
    manifest_name = FILE_OF_KIND[KIND_READS]
    problems = [f"{manifest_name}: {line}" for line in shape_problems(KIND_READS, manifest)]
    parsed = {KIND_READS: manifest}
    for kind in SAMPLE_KINDS:
        name = FILE_OF_KIND[kind]
        problems.extend(f"{name}: {line}" for line in shape_problems(kind, files.get(name)))
        parsed[kind] = files.get(name)
    ticket_files = {}
    for name in sorted(files):
        digits = ticket_file_digits(name)
        if digits is not None:
            value = files[name]
            problems.extend(f"{name}: {line}" for line in shape_problems(KIND_TICKET, value))
            ticket_files[name] = (digits, value)
    if problems:
        return problems, None
    problems.extend(manifest_problems(manifest, files))
    problems.extend(consistency_problems(parsed))
    plan_rows = plan_tickets(parsed[KIND_PLAN])
    question_needs = [need for need in _needs(parsed) if need["section"] == SECTION_QUESTION]
    now = parse_time(manifest["now"])
    parsed["tickets"] = {}
    for name, (digits, value) in ticket_files.items():
        file_problems = _ticket_file_problems(name, digits, value, plan_rows, question_needs, now)
        problems.extend(file_problems)
        if not file_problems:
            parsed["tickets"][value["number"]] = value
    problems.extend(coverage_problems(parsed, now))
    return problems, len(manifest["reads"])
