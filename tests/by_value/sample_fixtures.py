"""Small literals for the sample tests: the least data that holds the sample cases.

Each function returns a fresh value, so a test may change it. `parsed()` is what the core's checks
take; `files()` is the folder the manifest check takes. Not a test file: the tests import it.
"""

import copy

NOW = "2031-03-05T12:00:00Z"
REPO = "sample-org/sample-home"
OTHER_REPO = "sample-org/sample-public"
TIME_BOTH = "2031-03-05T11:59:00Z"
TIME_SPEND = "2031-03-05T10:00:00Z"
TIME_PLAN = "2031-03-05T11:50:00Z"
TIME_PLAN_FAILED = "2031-03-05T11:57:00Z"


def ticket(number, state="ready", blocked_by=(), title="A ticket"):
    blocked = list(blocked_by)
    text = "blocked by " + ", ".join(blocked) if state == "blocked" else state
    return {"number": number, "title": title, "state": state, "state_text": text, "blocked_by": blocked}


def block(title, status, tickets):
    return {
        "title": title, "status": status, "done": 0, "counted": len(tickets), "more": False, "empty": 0,
        "next": None, "tickets": list(tickets),
    }


def need(section, number, since):
    return {"section": section, "number": number, "title": "" if number is None else "A need", "labels": [], "lines": [], "since": since}


def launch(number, model, end, prs=()):
    return {
        "ticket": number, "closed": False, "role": "builder", "model": model, "state": "running" if end is None else "ended",
        "start": "2031-03-05T09:00:00Z", "end": end, "minutes": 10, "to_pr_minutes": None, "in_pr_minutes": None,
        "prs": list(prs),
    }


def pull(number, repository, state="open", draft=False, opened="2031-03-05T09:30:00Z"):
    return {
        "number": number, "state": state, "draft": draft, "opened": opened, "ended": None,
        "url": f"https://example.com/{repository}/pull/{number}", "repository": repository,
    }


def both():
    return {
        "version": 1, "repo": REPO, "read_at": TIME_BOTH, "days": 1, "not_read": [],
        "needs": [
            need("answer a question", 5001, "2031-03-05T08:00:00Z"),
            need("merge a pull request", 5006, "2031-03-05T08:00:00Z"),
            need("release", 5002, "2031-03-05T08:00:00Z"),
            need("session waiting on a tool call", 5003, None),
            need("not read in full", None, None),
            {**need("shaped, waiting", 5005, "2031-03-04T08:00:00Z"), "for_owner": False},
        ],
        "not_listed": "",
        "running": {"claude": 1, "codex": 1, "unknown": 1},
        "launches": [
            launch(5001, "claude-sample-1", None),
            launch(5002, "gpt-sample-1", None),
            launch(5003, "sample-model-x", None),
            launch(5004, "claude-sample-1", "2031-03-05T09:50:00Z", [
                pull(5006, OTHER_REPO, "merged"),
                pull(5007, REPO, None, None, None),
            ]),
        ],
    }


def spend():
    keys_obj = ("weights", "quota", "unmatched")
    keys_list = ("rows", "tickets", "reviews", "pulls", "entries", "codex", "unresolved_planners", "planners_before_window", "unknown_models")
    keys_int = ("unusable_quota_lines", "without_entry", "bad_records", "skipped_lines", "skipped_links", "unopened_files")
    inner = {key: {} for key in keys_obj}
    inner.update({key: [] for key in keys_list})
    inner.update({key: 0 for key in keys_int})
    inner["not_counted"] = ""
    return {"version": 1, "repo": REPO, "read_at": TIME_SPEND, "days": 1, "not_read": [], "spend": inner}


def cost():
    return {
        "version": 1, "repo": REPO, "read_at": TIME_BOTH, "days": 7, "not_read": [],
        "cost": [{"ticket": 5012, "title": "A sample ticket", "closed": False, "total_weighted": None,
                  "parts": [], "not_counted": [{"part": "building", "why": "no session file"}], "codex": []}],
        "reads": {"files": 1, "opened": 0, "cache": "reused"},
    }


def plan():
    running = [ticket(5001, "building")]
    return {
        "version": 1, "repo": REPO, "read_at": TIME_PLAN, "not_read": [],
        "period": {
            "start": "2031-03-03T00:00:00Z", "end": "2031-03-07T23:59:59Z",
            "day": {"number": 3, "of": 5, "ended": False},
            "goals": [
                block("Alpha (lane A)", "building", running),
                block("Beta (lane B)", "review", [ticket(5002, "building")]),
                block("Gamma (lane C)", "done", [ticket(5003, "building")]),
            ],
            "next": [],
            "closed": {"total": 0, "by_component": []},
        },
        "components": [{
            "name": "One", "slug": "one", "features_done": 0, "features_counted": 0, "features": [],
            "in_no_feature": {"tickets": [ticket(5005, "blocked", ["#5001"])], "blocked_or_outline": 1},
        }],
    }


def reads():
    return {
        "version": 1, "now": NOW,
        "reads": [
            {"feed": "work-status-both", "at": TIME_BOTH, "exit": 0, "file": "work-status-both.json"},
            {"feed": "work-status-spend", "at": TIME_SPEND, "exit": 0, "file": "work-status-spend.json"},
            {"feed": "plan-view", "at": TIME_PLAN, "exit": 0, "file": "plan-view.json"},
            {"feed": "plan-view", "at": TIME_PLAN_FAILED, "exit": 1, "file": None},
            {"feed": "work-status-cost", "at": TIME_BOTH, "exit": 0, "file": "work-status-cost.json"},
        ],
    }


def parsed():
    return {"work-status-both": both(), "work-status-spend": spend(), "plan-view": plan(),
            "work-status-cost": cost(), "reads": reads(), "tickets": ticket_reads()}


def files():
    return {
        "work-status-both.json": both(), "work-status-spend.json": spend(), "plan-view.json": plan(),
        "work-status-cost.json": cost(),
        "README.md": (), **{f"ticket-{number}.json": value for number, value in ticket_reads().items()},
    }


def ticket_reads():
    """Fresh tickets with an open question, scope with a pull, and nothing written."""
    def read(number, scope=None, newest=None, question=None, pulls=()):
        return {
            "version": 1, "repo": REPO, "read_at": "2031-03-05T11:58:30Z", "not_read": [], "number": number,
            "ticket": {
                "title": "A sample ticket", "state": "open", "labels": [],
                "url": f"https://github.com/{REPO}/issues/{number}", "blocked_by": [], "blocks": [],
                "pulls": list(pulls),
            },
            "scope": scope, "newest": newest, "question": question,
        }

    comment = {"heading": "Body", "url": "https://example.test/x", "created": "2031-03-04T16:30:00Z", "body": "Sample text"}
    question = {**comment, "heading": "Question", "answered": False, "answer_url": None}
    written = {**comment, "author": "sample-owner"}
    return {5012: read(5012, dict(written), dict(written), question),
            5011: read(5011, scope=dict(written), pulls=[pull(5041, REPO)]),
            5033: read(5033)}


def deep(value):
    return copy.deepcopy(value)
