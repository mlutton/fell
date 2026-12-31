"""Cost as a caller sees it on the Ticket and Work pages."""

import json
import unittest
from pathlib import Path

from fell.core.sample_check import sample_problems
from fell.core.shapes import parse_time
from fell.shell.app import Kept, create_app
from fell.shell.sample import load_folder, read_all

SAMPLE = Path(__file__).resolve().parents[2] / "sample"
COST = "work-status-cost"
FILE = COST + ".json"
NOW = parse_time("2031-03-05T12:00:00Z")
AT = "2031-03-05T11:30:00Z"


def value():
    return json.loads((SAMPLE / FILE).read_text(encoding="utf-8"))


def page(path, cost_reads):
    reads = read_all({"FELL_SOURCE": "sample", "FELL_SAMPLE_DIR": str(SAMPLE)}, None, "")
    kept = Kept([read for read in reads if read[0] != COST] + cost_reads)
    client = create_app(8420, kept, lambda: NOW).test_client()
    return client.get(path, headers={"Host": "localhost:8420"}).get_data(as_text=True)


class CostPages(unittest.TestCase):
    def test_unread_and_failed_cost(self):
        for reads, ticket_text, cell in (
            ([], "Cost not read yet", "Cost not read yet"),
            ([(COST, AT, 1, None)], "the read at 11:30 failed (exit 1)", "Cost read failed"),
        ):
            with self.subTest(reads=reads):
                self.assertIn(ticket_text, page("/ticket/5011", reads))
                self.assertIn(f'data-l="Cost">{cell}</td>', page("/work", reads))

    def test_ticket_absent_from_whole_and_partial_reads(self):
        for not_read in ([], ["A seed session could not be read"]):
            with self.subTest(not_read=not_read):
                cost = dict(value(), not_read=not_read)
                html = page("/ticket/5013", [(COST, AT, 3 if not_read else 0, cost)])
                self.assertIn("This read has no cost for this ticket", html)
                self.assertIn("open tickets and tickets closed in the last 7 days", html)
                self.assertEqual("figures may be low" in html, bool(not_read))

    def test_ticket_cost_survives_a_failed_ticket_read(self):
        cost = value()
        cost["reads"]["cache"] = "not written"
        html = page("/ticket/5012", [(COST, AT, 3, cost)])
        for text in ("No read is available yet", "weighted tokens (assumed weights)", "30 min ago",
                     "building: not counted (codex session)", "Codex tokens", "gpt-sample-1",
                     "Input 75, cached 20, output 15", "the cost cache was not written",
                     "A session had an unreadable usage record", "parts were not read; figures may be low"):
            self.assertIn(text, html)
        self.assertIn("Total:</b> not counted", html)

    def test_work_cells_other_tickets_and_notice_once(self):
        cost = value()
        cost["reads"]["cache"] = "not written"
        cost["cost"][0]["not_counted"] = [{"part": "architect", "why": "architect run"}]
        html = page("/work", [(COST, AT, 3, cost)])
        for cell in ("1560 + not counted", "not counted", "not in this read", "320"):
            self.assertIn(f'data-l="Cost">{cell}</td>', html)
        for notice in ("A session had an unreadable usage record", "the cost cache was not written"):
            self.assertEqual(html.count(notice), 1)
        other = html.split("Cost of other tickets", 1)[1]
        self.assertIn('href="/ticket/5048"', other)
        self.assertIn("Label the trays for the spring seedlings", other)
        self.assertIn("last 7 days", other)
        self.assertNotIn('href="/ticket/5011"', other)
        self.assertNotIn('href="/ticket/5012"', other)

    def test_null_part_and_last_good_cost(self):
        cost = value()
        cost["cost"][0]["parts"][0]["weighted"] = None
        later = (COST, "2031-03-05T11:45:00Z", 1, None)
        html = page("/ticket/5011", [(COST, AT, 3, cost), later])
        self.assertIn('data-l="Weighted">not counted</td>', html)
        self.assertIn("the read at 11:45 failed", html)
        self.assertIn("Showing the read from 11:30, 30 min ago", html)
        self.assertIn("Total:</b> 1560", html)

    def test_work_shows_the_window_even_when_every_ticket_is_in_a_lane(self):
        cost = value()
        cost["cost"].pop()
        html = page("/work", [(COST, AT, 3, cost)])
        self.assertIn("Cost of other tickets", html)
        self.assertIn("last 7 days", html)
        self.assertIn("No other tickets in this read", html)


class CostSample(unittest.TestCase):
    def test_sample_refuses_each_bad_value(self):
        cases = (
            (lambda cost: cost.update(extra=True), f"{FILE}: extra: extra key"),
            (lambda cost: cost["cost"][0]["parts"][0].update(part="planting"), "parts[0].part: wanted one of"),
            (lambda cost: cost["cost"][1]["not_counted"][0].update(why="too late"), "not_counted[0].why: wanted one of"),
            (lambda cost: cost["reads"].update(cache="gone"), "reads.cache: wanted one of"),
            (lambda cost: cost["cost"].append(dict(cost["cost"][0], total_weighted=42)), "duplicate ticket"),
            (lambda cost: cost["cost"][1]["not_counted"].clear(), "coverage: case cost-not-counted"),
        )
        for change, expected in cases:
            with self.subTest(expected=expected):
                files, manifest = load_folder(SAMPLE)
                change(files[FILE])
                problems, _ = sample_problems(manifest, files)
                self.assertTrue(any(expected in line for line in problems), problems)
