"""Lay out the cost picture without recomputing Home's figures."""

from fell.core.screens import age_text
from fell.core.shapes import COST_COUNTS


def _total(ticket):
    total = ticket["total_weighted"]
    return "not counted" if total is None else str(total)


def _cell(ticket):
    if ticket is None:
        return "not in this read"
    total = _total(ticket)
    if ticket["total_weighted"] is not None and ticket["not_counted"]:
        return f"{total} + not counted"
    return total


def _summary(row):
    good = row["good"]
    value = good[3] if good is not None else None
    attempt = row["attempt"]
    return {
        "state": row["state"],
        "read_at": good[1] if good is not None else None,
        "attempt_at": attempt[1] if attempt is not None else None,
        "age": age_text(row["good_age"]) if good is not None else None,
        "problem": row["problem"],
        "not_read": row["not_read"],
        "days": value["days"] if value is not None else None,
        "cache_not_written": value is not None and value["reads"]["cache"] == "not written",
    }


def _tickets(row):
    good = row["good"]
    return {ticket["ticket"]: ticket for ticket in good[3]["cost"]} if good is not None else {}


def ticket_cost(row, number):
    """The section for one ticket, including the cost feed's separate read status."""
    ticket = _tickets(row).get(number)
    return {
        **_summary(row),
        "ticket": ticket,
        "total": _total(ticket) if ticket is not None else None,
        "parts": [] if ticket is None else [
            {
                "name": part["part"],
                "weighted": "not counted" if part["weighted"] is None else part["weighted"],
                "counts": [part[kind] for kind in COST_COUNTS],
            }
            for part in ticket["parts"]
        ],
    }


def work_cost(row, shown):
    """Cost cells for the numbers already shown, and rows for every other cost ticket."""
    summary = _summary(row)
    if row["good"] is None:
        text = "Cost read failed" if row["state"] == "failed" else "Cost not read yet"
        return {**summary, "cells": dict.fromkeys(shown, text), "others": []}
    tickets = _tickets(row)
    return {
        **summary,
        "cells": {number: _cell(tickets.get(number)) for number in shown},
        "others": [
            {"number": number, "title": ticket["title"], "cell": _cell(ticket)}
            for number, ticket in tickets.items() if number not in shown
        ],
    }
