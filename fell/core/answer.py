"""Decisions for a Ticket answer, its single-use token and the script's result."""

from fell.core.access import safe_url
from fell.core.source import ALLOWED_SOURCES, SOURCE_HOME

ORIGIN_MESSAGE = "The request did not come from this page. Open the ticket in Fell and try again."
TOKEN_MESSAGE = "This answer form is no longer valid. Reload the ticket and try again."
ANSWER_FILE = "<answer file>"
ERROR_LINE_CHARACTERS = 300


def needs_new_browser(cookie):
    return cookie is None or cookie == ""


def remember_token(issued, token, browser, number, cap):
    """Return the newest `cap` tokens in order of issue, including this one."""
    updated = dict(issued)
    updated.pop(token, None)
    updated[token] = (browser, number)
    overflow = len(updated) - cap
    return dict(list(updated.items())[overflow:]) if overflow > 0 else updated


def answer_text(text):
    return text.replace("\r\n", "\n")


def answer_argv(number, file_path):
    return ["answer", str(number), file_path, "--via", "fell"]


def _string_or_missing(value):
    return value is None or isinstance(value, str)


def _header_values(values):
    return isinstance(values, tuple) and all(isinstance(value, str) for value in values)


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_facts(facts):
    return (
        isinstance(facts, dict)
        and isinstance(facts.get("source"), str)
        and facts["source"] in ALLOWED_SOURCES
        and _integer(facts.get("number"))
        and _integer(facts.get("port"))
        and isinstance(facts.get("host"), str)
        and facts.get("scheme") in ("http", "https")
        and _header_values(facts.get("origin"))
        and _header_values(facts.get("fetch_site"))
        and _string_or_missing(facts.get("cookie"))
        and _string_or_missing(facts.get("token"))
    )


def _refusal(status, message):
    return {"kind": "refused", "status": status, "message": message}


def repeated_fields(text_values, token_values):
    """Give the refusal for a form that sends either field more than once."""
    if len(text_values) > 1 or len(token_values) > 1:
        return _refusal(400, "The answer form sent a field twice. Reload the ticket and try again.")
    return None


def answer_failure(may_have_posted):
    """Describe an unexpected failure by whether the command may have run."""
    if may_have_posted:
        return {"kind": "unknown"}
    return {"kind": "not_posted", "message": "Reload the ticket and try again."}


def _decision(facts, issued):
    if not _valid_facts(facts) or not isinstance(issued, dict):
        return _refusal(400, "The answer request could not be read. Reload the ticket and try again.")
    token = facts.get("token")
    if not token or token not in issued:
        return _refusal(403, TOKEN_MESSAGE)
    if issued[token] != (facts.get("cookie"), facts["number"]):
        return _refusal(403, TOKEN_MESSAGE)
    origin = facts["origin"]
    if len(origin) > 1:
        return _refusal(403, ORIGIN_MESSAGE)
    if origin and origin[0] != f"{facts['scheme']}://{facts['host']}":
        return _refusal(403, ORIGIN_MESSAGE)
    fetch_site = facts["fetch_site"]
    if len(fetch_site) > 1:
        return _refusal(403, ORIGIN_MESSAGE)
    if fetch_site and fetch_site[0] != "same-origin":
        return _refusal(403, ORIGIN_MESSAGE)
    text = facts.get("text")
    if not isinstance(text, str) or any("\ud800" <= character <= "\udfff" for character in text):
        return _refusal(400, "The answer text could not be read. Enter your answer and try again.")
    kind = "run" if facts["source"] == SOURCE_HOME else "show"
    return {"kind": kind, "text": answer_text(text), "argv": answer_argv(facts["number"], ANSWER_FILE)}


def decide_and_spend(facts, issued):
    """Return the decision with a new store, spending the token only on run or show."""
    decision = _decision(facts, issued)
    remaining = dict(issued) if isinstance(issued, dict) else issued
    if decision["kind"] in ("run", "show"):
        del remaining[facts["token"]]
    return decision, remaining


def answer_may_have_posted(end):
    """Whether the command's end leaves open the possibility it posted."""
    return end != "not_started"


def answer_result(end, exit_code, out, err):
    """Return (kind, error line, link) from the script's end and streams."""
    error_lines = err.splitlines()
    line = error_lines[0][:ERROR_LINE_CHARACTERS] if error_lines else ""
    if not answer_may_have_posted(end):
        return "not_posted", line, None
    if end == "exited" and exit_code in (1, 2):
        return "refused", line, None
    output_line = out.removesuffix("\r\n") if out.endswith("\r\n") else out.removesuffix("\n")
    link = safe_url(output_line)
    if end == "exited" and exit_code == 0 and link and link.startswith("https://github.com/"):
        return "posted", "", link
    return "unknown", line, link
