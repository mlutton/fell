"""Decisions for stopping Fell while commands it started may still be running."""

from fell.core.answer import answer_result

TICKET_READ = "ticket"
ANSWER = "answer"
SECOND_STOP_SIGNALS = ("SIGINT", "SIGTERM")


def stops_after(stops, signal_name):
    """The number of stops after a signal. The first of any starts the stop; after that only SIGINT and SIGTERM
    count, so the pair of SIGHUPs a closing terminal sends is one stop."""
    if stops == 0:
        return 1
    return stops + 1 if signal_name in SECOND_STOP_SIGNALS else stops


def command_action(kind, stops):
    """What a stop does to a running command: "leave" (no stop), "wait" (an answer at the first stop, which
    may be posting) or "kill". A kind that is not known is killed."""
    if stops == 0:
        return "leave"
    if kind == ANSWER and stops == 1:
        return "wait"
    return "kill"


def may_start(stops):
    return stops == 0


def waiting_line(limit_seconds):
    return f"fell: waiting for an answer that is still posting, at most {limit_seconds} s; stop again to end it now"


def ended_line(number, kind, error_line, link):
    """The line for an answer that ended during the wait, from `answer_result`'s values."""
    start = f"fell: the answer on ticket {number} ended: "
    if kind == "posted":
        return f"{start}posted {link}"
    if kind == "refused":
        return f"{start}refused: {error_line}"
    if kind == "not_posted":
        return f"{start}not posted"
    return f"{start}unknown; check ticket {number} on GitHub"


def killed_line(number):
    """The one line for an answer that a second stop ended."""
    return f"fell: ended the answer command on ticket {number}; it may have posted: check the ticket on GitHub"


def end_report(number, killed, result, started):
    """The line for an answer runner that has returned. `killed` says a second stop ended its command;
    `result` is what the runner returned, or None when it raised, where `started` says whether the command
    had started and so may have posted."""
    if killed:
        return killed_line(number)
    if result is None:
        return ended_line(number, "unknown" if started else "not_posted", "", None)
    return ended_line(number, *answer_result(*result))
